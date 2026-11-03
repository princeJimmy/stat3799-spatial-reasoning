"""Continue the frozen run with adaptive request admission."""
import json
import sys
import threading
from pathlib import Path

import objlist_v1_fresh as workflow

ex = workflow.ex
source = Path(__file__).resolve()
note = ex.OUT / 'FIRST_RUN_NOTE.md'
manifest = ex.OUT / 'parallel_source_hashes.json'
ex.NEW_CODE += (source.name,)
workflow.release.CODE += (source.name,)


def verify_supplement(digest):
    if ex.sha(manifest) != digest:
        raise ValueError('Parallel manifest checksum changed')
    expected = {str(path): ex.sha(path) for path in (source, note)}
    if ex.read(manifest) != expected:
        raise ValueError('Parallel source or first-run note changed')


class AdaptiveClient(ex.Client):
    throttled = threading.Event()

    def __init__(self, endpoint, key):
        super().__init__(endpoint, key)
        self.admission = threading.Condition()
        self.active = 0
        self.limit = 2 if self.throttled.is_set() else 4
        self.throttle_streak = 0

    def halt(self, reason):
        super().halt(reason)
        with self.admission:
            self.admission.notify_all()

    def admit(self, cell, number, request_file):
        with self.admission:
            self.admission.wait_for(lambda: self.stop.is_set() or self.active < self.limit)
            if self.stop.is_set():
                return None
            self.active += 1
        record = None
        try:
            verify_supplement(self.supplement_digest)
            record = super().admit(cell, number, request_file)
            return record
        finally:
            if record is None:
                self.release_slot()

    def release_slot(self):
        with self.admission:
            self.active -= 1
            self.admission.notify_all()

    def settle(self, cell, number, record):
        try:
            with self.admission:
                status = record.get('http_status')
                code = str(record.get('error_code') or '').lower()
                limited = status == 429 or any(mark in code for mark in ('throttl', 'ratelimit', 'rate_limit', 'toomanyrequests'))
                self.throttle_streak = self.throttle_streak + 1 if limited else 0
                if self.limit == 4 and (status == 429 or self.throttle_streak >= 2):
                    self.limit = 2
                    self.throttled.set()
                    print(json.dumps(dict(event='rate_limit', http_status=status,
                                          workers=2, at=ex.now(), cell_id=cell['cell_id'])), flush=True)
            super().settle(cell, number, record)
        finally:
            self.release_slot()


def run_phase(phase):
    result = ex.run(phase, 1800, 4, workflow.ENV)
    workflow.report(result)
    if result.get('stop_reason'):
        raise RuntimeError('Experiment stopped: ' + result['stop_reason'])
    workflow.require_terminal(phase)


def main(digest):
    verify_supplement(digest)
    ex.validate('dev')
    AdaptiveClient.supplement_digest = digest
    ex.engine.Client = AdaptiveClient
    run_phase('dev')
    workflow.analyze('select')
    log = ex.OUT / 'dev_log.md'
    with log.open('a', encoding='utf-8') as stream:
        stream.write('\n第一次运行及排除说明见 [FIRST_RUN_NOTE.md](FIRST_RUN_NOTE.md)。\n')
        if (ex.OUT / 'interrupted_cells.json').exists():
            stream.write('\n中断请求和费用预留见 [interrupted_cells.json](interrupted_cells.json)。\n')
    workflow.report(ex.freeze('test'))
    workflow.report(ex.validate('all'))
    run_phase('test')
    workflow.analyze('test')
    verify_supplement(digest)
    workflow.publish()


if __name__ == '__main__':
    main(sys.argv[1])
