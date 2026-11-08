"""User-authorized budget/queue amendment; original scientific files stay frozen."""
import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

import vsi_objlist_v1_inputs as i
import vsi_objlist_v1_runtime as r
import vsi_objlist_v1_workflow as w

ROOT, OUT, PRIVATE = i.ROOT, i.OUT, r.PRIVATE
PLAN = OUT / 'amendment_plan.json'
BUDGET_MICROCNY = 48_000_000
WORKERS, LIMITED_WORKERS = 6, 4
RATE_COUNT, RATE_SECONDS = 3, 60
TERMINAL = ('ok', 'transport_failure')


def write(path, value, replace=False):
    if isinstance(value, dict) and 'budget_cny' in value:
        value = dict(value, budget_cny=48)
    r.base.raw_write(path, value, replace=replace)


def configure():
    r.engine.BUDGET_MICROCNY = BUDGET_MICROCNY
    r.engine.write = write


def ordered_pending(cells, state):
    """Group by question; start with questions still pending in stage1, then others."""
    pending = [c for c in cells if state(c) not in TERMINAL]
    ids = list(dict.fromkeys(c['qid'] for c in pending))
    unfinished_stage1 = {c['qid'] for c in pending if c['phase'] == 'stage1'}
    ids = [q for q in ids if q in unfinished_stage1] + [q for q in ids if q not in unfinished_stage1]
    by_question = {q: [] for q in ids}
    for c in pending:
        by_question[c['qid']].append(c)
    return [c for q in ids for c in by_question[q]]


def freeze():
    if any((OUT / n).exists() for n in ('scores.json', 'paired_scores.json', 'RUN_CLOSED.json', 'completion.json')):
        raise ValueError('Scores or closure already exist; cannot claim pre-scoring amendment')
    plan = i.load_plan('test')
    i.load_plan('pilot')
    starts = {p.name for p in (PRIVATE / 'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (PRIVATE / 'attempts').glob('*.json')}
    if starts != attempts:
        raise ValueError('Unresolved prior dispatch; do not retry unknown completion')
    if not i.read(OUT / 'pilot_gate.json')['passed']:
        raise ValueError('Original parsing/stage1 pilot gate not passed')
    paths = [p for directory in ('attempt_starts', 'attempts', 'responses', 'requests')
             for p in (PRIVATE / directory).glob('*.json')]
    prior = {str(p): i.sha(p) for p in paths}
    i.save(OUT / 'amendment_preserved_records.json', prior)
    i.save(OUT / 'amendment_budget_start.json', i.read(PRIVATE / 'budget_ledger.json'))
    before = OUT / 'amendment_pause_before.md'
    i.text(before, (OUT / 'PAUSE_NOTE.md').read_text())
    pending = ordered_pending(plan['cells'], r.engine.state)
    if len(pending) != 2608:
        raise ValueError('Expected 812 completed and 2608 remaining formal cells')
    files = list(ROOT.glob('vsi_objlist_v1_amended*.py')) + list(ROOT.glob('test_vsi_objlist_v1_amended*.py'))
    files += [OUT / n for n in ('AMENDMENT.md', 'AMENDMENT.sha256', 'amendment_preserved_records.json',
                               'amendment_budget_start.json', 'amendment_pause_before.md')]
    for phase in ('pilot', 'test', 'stage1', 'stage2'):
        files += [OUT / f'{phase}_request_plan.json', OUT / f'{phase}_request_plan.sha256.json',
                  i.LOCAL / f'{phase}_request_plan.json']
    payload = dict(created_at=r.engine.now(), budget_cny=48, original_budget_cny=38,
        restore_stage2=True, workers=6, rate_limit=dict(count=3, window_seconds=60, reduce_to=4),
        ordering='Questions with stage1 still pending first, then other questions; original order within each group; original six-condition order within question.',
        sources={str(p): i.sha(p) for p in files}, prior_completed_formal_cells=812,
        queue=[dict(cell_id=c['cell_id'], cell_sha256=c['cell_sha256'], phase=c['phase'], qid=c['qid'],
                    state_at_amendment=r.engine.state(c)) for c in pending],
        references_and_scores_read=False, total_formal_cells=3420)
    i.save(PLAN, payload)
    i.save(OUT / 'amendment_plan.sha256.json', dict(sha256=i.sha(PLAN)))


def load_queue(verify_images=False):
    if i.sha(PLAN) != i.read(OUT / 'amendment_plan.sha256.json')['sha256']:
        raise ValueError('Amended plan changed')
    amended = i.read(PLAN)
    for p, h in amended['sources'].items():
        if i.sha(p) != h:
            raise ValueError('Amended source changed: ' + p)
    for p, h in i.read(OUT / 'amendment_preserved_records.json').items():
        if i.sha(p) != h:
            raise ValueError('Prior result/attempt changed: ' + p)
    original = i.load_plan('test', verify_images)
    lookup = {c['cell_id']: c for c in original['cells']}
    cells = [lookup[row['cell_id']] for row in amended['queue']]
    if len({c['cell_id'] for c in cells}) != len(cells):
        raise ValueError('Duplicate queued cell')
    for row, cell in zip(amended['queue'], cells, strict=True):
        if row['cell_sha256'] != cell['cell_sha256']:
            raise ValueError('Request changed under execution amendment')
    return amended, original, cells


def require_committed():
    r.require_preregistered()
    for name in ('AMENDMENT.md', 'AMENDMENT.sha256', 'amendment_plan.json', 'amendment_plan.sha256.json'):
        for rev in ('HEAD', 'origin/main'):
            if w.git('show', f'{rev}:work/gpt4scene_smoke/results/vsi_objlist_v1/{name}') != (OUT / name).read_bytes():
                raise ValueError('Amendment is not committed/pushed or changed')


class Client(r.Client):
    def __init__(self, *args):
        super().__init__(*args)
        self.limit = 4 if (PRIVATE / 'rate_limit_amended.json').exists() else 6
        now = time.time()
        events = [i.read(p)['unix_time'] for p in (PRIVATE / 'amended_rate_events').glob('*.json')]
        self.throttles = deque(sorted(t for t in events if t >= now - RATE_SECONDS))

    def budget_snapshot(self):
        return dict(r.engine.Client.budget_snapshot(self), budget_cny=48, prices=i.PRICES,
                    workers=self.limit, scope='All vsi_objlist_v1 attempts including pre-amendment usage and unknown reserves')

    def observe_rate(self, cell, number, record):
        with self.slots:
            now = time.time()
            while self.throttles and self.throttles[0] < now - RATE_SECONDS:
                self.throttles.popleft()
            if record.get('http_status') == 429:
                self.throttles.append(now)
                write(PRIVATE / 'amended_rate_events' / f'{cell["cell_id"]}_{number}.json',
                      dict(cell_id=cell['cell_id'], attempt=number, unix_time=now, at=r.engine.now(), http_status=429))
            if self.limit == 6 and len(self.throttles) >= RATE_COUNT:
                self.limit = 4
                write(PRIVATE / 'rate_limit_amended.json', dict(workers=4, at=r.engine.now(),
                    reason='at least three HTTP 429 responses within 60 seconds', cell_id=cell['cell_id']))
                print('Repeated HTTP 429: concurrency permanently reduced from 6 to 4.', flush=True)
                self.slots.notify_all()

    def settle(self, cell, number, record):
        try:
            body = record.get('response_json') or {}
            if record['status'] == 'ok':
                if body.get('model') != cell['generation']['model']:
                    self.halt('unexpected_model')
                if r.known_cost(cell['config'], record.get('usage')) is None:
                    self.halt('missing_usage')
                if record.get('reasoning_content'):
                    self.halt('unexpected_thinking_content')
            if record.get('http_status') in (401, 403):
                self.halt('api_access_denied')
            self.observe_rate(cell, number, record)
            r.engine.Client.settle(self, cell, number, record)
            cost = r.known_cost(cell['config'], record.get('usage'))
            if cost is not None and cost > cell['reserved_cost_microcny']:
                self.halt('usage_exceeds_reservation')
        finally:
            self.release()


def export():
    r.public_export()
    for p in (PRIVATE / 'amended_rate_events').glob('*.json'):
        i.save(OUT / 'runtime/amended_rate_events' / p.name, i.read(p))
    rate = PRIVATE / 'rate_limit_amended.json'
    if rate.exists():
        i.save(OUT / 'runtime/rate_limit_amended.json', i.read(rate))


def run_batch(max_questions=50):
    configure()
    with r.engine.runner_lock():
        require_committed()
        amended, original, queue = load_queue(True)
        for cell in original['cells']:
            if r.engine.state(cell) in ('unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'):
                raise ValueError('Unresolved or inconsistent prior dispatch: ' + cell['cell_id'])
        pending = [c for c in queue if r.engine.state(c) not in TERMINAL]
        ids = set(list(dict.fromkeys(c['qid'] for c in pending))[:max_questions])
        jobs = [c for c in pending if c['qid'] in ids]
        if not jobs:
            return dict(stop_reason=None, complete=True)
        endpoint, key = r.config()
        if endpoint != original['endpoint']:
            raise ValueError('Frozen endpoint changed')
        sources = dict(original['sources'], **amended['sources'])
        for p in (PLAN, OUT / 'amendment_plan.sha256.json'):
            sources[str(p)] = i.sha(p)
        client = Client(endpoint, key, r.FrozenGuard(sources))
        batch = 'amended_' + w.stamp()
        write(PRIVATE / 'batches' / (batch + '_start.json'), dict(stage='mixed',
            cells=[c['cell_id'] for c in jobs], workers=6, budget_cny=48, amendment_sha256=i.sha(OUT / 'AMENDMENT.md')))
        counts = Counter()
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = {pool.submit(client.request, c): c for c in jobs}
            for future in as_completed(futures):
                cell = futures[future]
                try:
                    status = future.result()
                except Exception as exc:
                    client.halt('runner_error')
                    write(PRIVATE / 'runner_errors' / f'{batch}_{cell["cell_id"]}.json',
                          dict(cell_id=cell['cell_id'], type=type(exc).__name__))
                    status = 'runner_error'
                counts[status] += 1
                write(PRIVATE / 'checkpoint.json', dict(stage='mixed', batch=batch, finished=sum(counts.values()),
                    planned=len(jobs), counts=dict(counts), stop_reason=client.reason), replace=True)
                if sum(counts.values()) % 10 == 0:
                    with client.lock:
                        snapshot = client.budget_snapshot()
                    print(dict(batch=batch, finished=sum(counts.values()), planned=len(jobs), counts=dict(counts),
                               exposure_cny=snapshot['budget_exposure_cny'], workers=client.limit), flush=True)
        result = dict(stop_reason=client.reason, counts=r.stage_counts(original), budget=client.budget_snapshot(),
                      complete=r.terminal(original))
        write(PRIVATE / 'batches' / (batch + '_result.json'), result)
        export()
        if client.reason:
            i.save(OUT / 'events' / (batch + '_stop.json'), result)
        print(result, flush=True)
        return result


def workflow():
    with (OUT / '.workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require_committed()
        w.tests()
        load_queue(True)
        while not r.terminal(i.load_plan('test', False)):
            log = OUT / f'amended_batch_{w.stamp()}.log'
            with log.open('xb') as stream:
                proc = subprocess.run([sys.executable, '-u', '-B', str(Path(__file__).resolve()), 'batch'],
                    cwd=ROOT, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
            export()
            w.checkpoint(f'Record amended VSI object-list mixed-queue checkpoint (exit {proc.returncode})')
            w.push()
            print('Batch', log.name, 'exit', proc.returncode, flush=True)
            if proc.returncode:
                print('STOP: dispatch halted; all records retained; no scoring.', flush=True)
                return proc.returncode
        # No reference access until every formal cell has terminated.
        load_queue(False)
        w.close_run('all_registered_phases_finished_under_amendment')
        import vsi_objlist_v1_amended_analysis as analysis
        analysis.analyze()
        w.tests(complete=True)
        i.save(OUT / 'completion.json', dict(at=r.engine.now(), status='scored_and_validated',
            all_tests_passed=True, amendment_sha256=i.sha(OUT / 'AMENDMENT.md')))
        w.checkpoint('Score completed VSI object-list H1 and H2 under budget amendment')
        print('Completed', w.push(), flush=True)
        return 0


def start():
    require_committed()
    load_queue(True)
    with (OUT / '.start.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pidfile = OUT / 'run.pid'
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError('Recorded PID exists; refusing duplicate launch')
        log = OUT / f'workflow_amended_{w.stamp()}.log'
        with log.open('xb') as stream:
            proc = subprocess.Popen(['/usr/bin/nohup', '/usr/bin/caffeinate', '-dimsu', sys.executable,
                '-u', '-B', str(Path(__file__).resolve()), 'workflow'], cwd=ROOT, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        pidfile.write_text(str(proc.pid) + '\n')
        at = datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat()
        with (OUT / 'PAUSE_NOTE.md').open('a') as f:
            f.write(f'\n恢复时间：{at}；按AMENDMENT.md续跑，合并队列、总并发6（大量429降4）、总预算¥48；后台PID {proc.pid}。\n')
            f.flush()
            os.fsync(f.fileno())
        i.save(OUT / 'events' / ('amended_launch_' + w.stamp() + '.json'),
            dict(at=at, pid=proc.pid, log=str(log), budget_cny=48, workers=6))
        print(dict(pid=proc.pid, log=str(log)), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'validate', 'batch', 'workflow', 'start'))
    args = parser.parse_args()
    if args.action == 'freeze':
        freeze()
    elif args.action == 'validate':
        print('Frozen mixed queue:', len(load_queue(True)[2]))
    elif args.action == 'start':
        start()
    elif args.action == 'workflow':
        raise SystemExit(workflow())
    else:
        signal.signal(signal.SIGTERM, r.stop_handler)
        signal.signal(signal.SIGINT, r.stop_handler)
        result = run_batch()
        raise SystemExit(2 if result.get('stop_reason') else 0)
