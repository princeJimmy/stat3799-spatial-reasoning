#!/usr/bin/env python3
"""Resume only the 63 authorized unfinished thinking cells under amended CNY60.

The original engine, plans, generation settings and provenance stay immutable.
Validation and status never read credentials. Only run enters the verified
runtime budget context and calls the original engine's request implementation.
"""
import argparse
import collections
import concurrent.futures
import contextlib
from pathlib import Path
import re
import sys

_previous_bytecode_setting = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    import analysis_v2_experiment as engine
finally:
    sys.dont_write_bytecode = _previous_bytecode_setting

WRAPPER = Path(__file__).resolve()
AUTHORIZATION = '提高到¥60，仅续跑剩余63题'
SCOPE = 'analysis_v2 only; unfinished devthinking only'
NEW_BUDGET_MICROCNY = 60_000_000


def amendment_path():
    return engine.OUT / 'budget_amendment_60.json'


def checksum_path():
    return engine.OUT / 'budget_amendment_60.sha256.json'


def resolve_source(value):
    path = Path(value)
    return path.resolve() if path.is_absolute() else (engine.ROOT / path).resolve()


def checked_hashes(mapping, label):
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError(f'{label} must be a nonempty path-to-sha256 dictionary')
    result = {}
    for name, expected in mapping.items():
        path = resolve_source(name)
        if path.name.startswith('.env') or path == (engine.ROOT / 'data/annotation/scanqa_val.json').resolve():
            raise ValueError('Credential/original annotation sources are forbidden')
        if path == amendment_path().resolve() or path == checksum_path().resolve():
            raise ValueError('Amendment must not hash itself or its checksum')
        if path in result or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected):
            raise ValueError(f'Duplicate path or malformed checksum in {label}')
        if engine.sha(path) != expected:
            raise ValueError(f'{label} hash mismatch: {path.name}')
        result[path] = expected
    return result


def load_and_validate():
    path = amendment_path()
    checksum = engine.read(checksum_path())
    if checksum.get('file') != path.name or checksum.get('sha256') != engine.sha(path):
        raise ValueError('Budget amendment checksum mismatch')
    amendment = engine.read(path)
    if (amendment.get('approved') is not True or
            type(amendment.get('old_budget_cny')) is not int or amendment['old_budget_cny'] != 40 or
            type(amendment.get('new_budget_cny')) is not int or amendment['new_budget_cny'] != 60):
        raise ValueError('Only explicitly approved40-to60CNY amendment is supported')
    authorization = amendment.get('authorization_text')
    if not isinstance(authorization, str) or re.sub(r'\s+', '', authorization) != AUTHORIZATION:
        raise ValueError('Budget amendment authorization text does not match the user instruction')
    if amendment.get('effective_scope') != SCOPE:
        raise ValueError('Budget amendment scope must be unfinished devthinking only')
    if (resolve_source(amendment.get('wrapper_file', '')) != WRAPPER or
            amendment.get('wrapper_sha256') != engine.sha(WRAPPER)):
        raise ValueError('Resume wrapper hash was not frozen in the amendment')
    sources = checked_hashes(amendment.get('files'), 'Amendment source')
    required = {WRAPPER, Path(engine.__file__).resolve(),
                engine.OUT / 'test_request_plan.json', engine.OUT / 'thinking_request_plan.json',
                engine.OUT / 'input_provenance.json', engine.OUT / 'budget40_stop_snapshot.json',
                engine.OUT / 'budget40_stop.json'}
    required = {p.resolve() for p in required}
    if not required.issubset(sources):
        raise ValueError('Amendment lacks required wrapper/engine/plan/provenance/old-stop hashes')
    if sources[WRAPPER] != amendment['wrapper_sha256']:
        raise ValueError('Conflicting wrapper checksums in amendment')
    validation = engine.validate('all')
    plans = engine.load_plans('all')
    cells = {c['cell_id']: c for plan in plans for c in plan['cells']}
    if len(cells) != 1200:
        raise ValueError('Expected original1200 frozen cells')
    pending_list = amendment.get('pending_cells')
    if not isinstance(pending_list, list) or len(pending_list) != 63:
        raise ValueError('Amendment must freeze exactly63 originally unfinished cells')
    pending = {}
    for item in pending_list:
        cid = item.get('cell_id')
        if cid in pending or cid not in cells or item.get('cell_sha256') != cells[cid]['cell_sha256']:
            raise ValueError('Duplicate, unknown or altered authorized pending cell')
        cell = cells[cid]
        if (cell['phase'] != 'thinking' or cell['stage'] != 'dev' or cell['config'] != 'thinking' or
                cell['generation'] != dict(engine.GEN, enable_thinking=True)):
            raise ValueError('Only original unchanged devthinking cells may resume')
        pending[cid] = cell
    terminals = checked_hashes(amendment.get('prior_terminal_responses'), 'Prior terminal response')
    if len(terminals) != 1137:
        raise ValueError('Amendment must preserve1137 previous terminal responses')
    terminal_ids = set()
    terminal_statuses = collections.Counter()
    failure_stages = collections.Counter()
    for response_path in terminals:
        response = engine.read(response_path)
        cid = response.get('cell_id')
        if (response_path.parent != (engine.OUT / 'responses').resolve() or
                cid in terminal_ids or cid not in cells or cid in pending or
                response_path.name != f'{cid}.json' or
                response.get('cell_sha256') != cells[cid]['cell_sha256'] or
                response.get('config') != cells[cid]['config'] or response.get('stage') != cells[cid]['stage']):
            raise ValueError('Previous terminal response does not match the original frozen cell')
        terminal_ids.add(cid)
        terminal_statuses[response.get('status')] += 1
        if response.get('status') == 'transport_failure':
            failure_stages[cells[cid]['stage']] += 1
    if terminal_statuses != {'ok': 1123, 'transport_failure': 14}:
        raise ValueError('Previous terminal response counts must be1123ok plus13testfail and1devfail')
    if failure_stages != {'test': 13, 'dev': 1}:
        raise ValueError('Preserve exactly13 test failures and1 devthinking failure without rerunning them')
    if terminal_ids | set(pending) != set(cells) or terminal_ids & set(pending):
        raise ValueError('Prior terminals and authorized pending cells must partition the original plan')
    expected_order = [c['cell_id'] for plan in plans for c in plan['cells'] if c['cell_id'] in pending]
    if list(pending) != expected_order:
        raise ValueError('Authorized63-cell order must follow the original frozen plan')
    snapshot = engine.read(engine.OUT / 'budget40_stop_snapshot.json')
    snapshot_pending = {x['cell_id']: x for x in snapshot['thinking_unfinished']}
    if (set(snapshot_pending) != set(pending) or snapshot.get('thinking_unfinished_count') != 63 or
            snapshot.get('thinking_unfinished_previously_attempted') != 0 or snapshot.get('thinking_unstarted') != 63 or
            collections.Counter(x['attempts_started'] for x in snapshot_pending.values()) != {0: 63}):
        raise ValueError('Old40CNY budget snapshot must establish the same63 entirely unstarted cells')
    amendment_sha = engine.sha(path)
    states = collections.Counter()
    for cid, cell in cells.items():
        current = engine.state(cell)
        if current in {'unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'}:
            raise ValueError('Unknown or inconsistent previous dispatch must be resolved before any new calls')
        if cid in terminal_ids:
            continue
        states[current] += 1
        original_count = snapshot_pending[cid]['attempts_started']
        for number in range(1, 5):
            started, completed = engine.attempt_paths(cid, number)
            if number <= original_count:
                if not started.exists() or not completed.exists() or started.resolve() not in sources or completed.resolve() not in sources:
                    raise ValueError('Old partial attempt logs must be preserved by amendment source hashes')
            elif started.exists() or completed.exists():
                if not started.exists() or not completed.exists():
                    raise ValueError('Unknown continuation dispatch blocks further calls')
                for log_path in (started, completed):
                    record = engine.read(log_path)
                    if (record.get('budget_amendment_sha256') != amendment_sha or
                            record.get('cell_sha256') != cell['cell_sha256'] or record.get('attempt') != number):
                        raise ValueError('Continuation log lacks this exact amendment/cell/attempt authorization')
        # Check all cell-prefixed logs, not just the four supported attempt slots.
        permitted = {f'{cid}_{n}.json' for n in range(1, 5)}
        if any(p.name not in permitted for folder in ('attempt_starts', 'attempts')
               for p in (engine.OUT / folder).glob(f'{cid}_*.json')):
            raise ValueError('A continuation cell exceeds the original four-attempt limit')
        response_path = engine.OUT / 'responses' / f'{cid}.json'
        if response_path.exists() and engine.read(response_path).get('budget_amendment_sha256') != amendment_sha:
            raise ValueError('New terminal response lacks the authorized budget amendment')
    all_responses = {p.resolve() for p in (engine.OUT / 'responses').glob('*.json')}
    allowed_responses = set(terminals) | {(engine.OUT / 'responses' / f'{cid}.json').resolve() for cid in pending}
    if not all_responses.issubset(allowed_responses):
        raise ValueError('Unplanned response file exists outside authorized continuation scope')
    return dict(amendment=amendment, amendment_sha256=amendment_sha, cells=pending, plans=plans,
                summary=dict(valid=True, api_called=False, budget_cny=60, original_budget_cny=40,
                             authorized_cells=63, current_authorized_cell_states=dict(states),
                             prior_terminal_responses=1137, protected_files=len(sources),
                             budget_amendment_sha256=amendment_sha, original_engine_validation=validation))


@contextlib.contextmanager
def amended_runtime_budget():
    if engine.BUDGET_MICROCNY != 30_000_000:
        raise RuntimeError('Unexpected original runtime budget; refusing an unreviewed limit')
    engine.BUDGET_MICROCNY = NEW_BUDGET_MICROCNY
    try:
        yield
    finally:
        engine.BUDGET_MICROCNY = 30_000_000


class Budget60Client(engine.Client):
    def __init__(self, endpoint, key, amendment_sha256, cells):
        if engine.BUDGET_MICROCNY != NEW_BUDGET_MICROCNY:
            raise RuntimeError('Verified60CNY runtime context is required')
        self.amendment_sha256 = amendment_sha256
        self.authorized_cells = cells
        super().__init__(endpoint, key)

    def check_cell(self, cell):
        if cell['cell_id'] not in self.authorized_cells or cell != self.authorized_cells[cell['cell_id']]:
            raise ValueError('Cell is outside the exact authorized63-cell continuation')

    def request(self, cell):
        self.check_cell(cell)
        return super().request(cell)

    def budget_snapshot(self):
        result = super().budget_snapshot()
        result.update(budget_cny=60, original_budget_cny=40,
                      budget_amendment_sha256=self.amendment_sha256)
        return result

    def admit(self, cell, number, request_file):
        """Original admission policy, with amendment metadata and a separate stop file."""
        self.check_cell(cell)
        if not 1 <= number <= 4:
            raise ValueError('The original cumulative four-attempt limit remains in force')
        started, _ = engine.attempt_paths(cell['cell_id'], number)
        reserve = cell['reserved_cost_microcny']
        with self.condition:
            while True:
                if self.stop.is_set():
                    return None
                if self.reserved + reserve <= engine.BUDGET_MICROCNY:
                    break
                if any(x['inflight'] for x in self.accounting.values()):
                    self.condition.wait(timeout=1)
                    continue
                self.reason = self.reason or 'budget_stopped'
                self.stop.set()
                engine.write(engine.OUT / 'budget60_stop.json', dict(stopped_at=engine.now(),
                      cell_id=cell['cell_id'], budget_exposure_cny=self.reserved / 1e6,
                      next_reservation_cny=reserve / 1e6, budget_cny=60, original_budget_cny=40,
                      budget_amendment_sha256=self.amendment_sha256, dispatched=False), replace=True)
                self.save_budget()
                self.condition.notify_all()
                return None
            record = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'],
                          config=cell['config'], stage=cell['stage'], phase=cell['phase'],
                          scene_id=cell['scene_id'], qid=cell['qid'], attempt=number,
                          started_at=engine.now(), request_file=str(request_file),
                          reserved_cost_microcny=reserve, reserved_cost_cny=reserve / 1e6,
                          original_reserve_microcny=reserve, settled_known_microcny=0,
                          uncertain_reserve_microcny=reserve, budget_cny=60,
                          budget_amendment_sha256=self.amendment_sha256)
            engine.write(started, dict(record, status='started', usage=None, raw_response=None))
            self.accounting[started.name] = dict(original_reserve_microcny=reserve,
                    settled_known_microcny=0, uncertain_reserve_microcny=reserve, inflight=True)
            self.reserved += reserve
            self.save_budget()
            return record

    def finish(self, cell, attempt, number):
        destination = engine.OUT / 'responses' / f"{cell['cell_id']}.json"
        if destination.exists():
            return super().finish(cell, attempt, number)
        result = dict(cell, status=attempt['status'], answer=attempt.get('answer'),
                      reasoning_content=attempt.get('reasoning_content'), usage=attempt.get('usage'),
                      response_id=attempt.get('response_id'), finish_reason=attempt.get('finish_reason'),
                      http_status=attempt.get('http_status'), latency_seconds=attempt.get('latency_seconds'),
                      original_reserve_microcny=attempt.get('original_reserve_microcny'),
                      settled_known_microcny=attempt.get('settled_known_microcny'),
                      uncertain_reserve_microcny=attempt.get('uncertain_reserve_microcny'),
                      attempts=number, raw_response_file=str(engine.attempt_paths(cell['cell_id'], number)[1]),
                      completed_at=engine.now(), budget_cny=60,
                      budget_amendment_sha256=self.amendment_sha256)
        engine.write(destination, result)
        return result['status']


def validate():
    return load_and_validate()['summary']


def status(context=None):
    context = load_and_validate() if context is None else context
    result = engine.status('all')
    result.update(budget_cny=60, original_budget_cny=40,
                  budget_amendment_sha256=context['amendment_sha256'],
                  authorized_continuation_cells=63,
                  continuation_states=dict(collections.Counter(engine.state(c) for c in context['cells'].values())))
    return result


def run(max_jobs=63, workers=4, env_file=None):
    if type(max_jobs) is not int or not 1 <= max_jobs <= 63 or type(workers) is not int or not 1 <= workers <= 12:
        raise ValueError('Use max-jobs1..63 and workers1..12; default workers4')
    with engine.runner_lock():
        context = load_and_validate()
        jobs = [c for c in context['cells'].values() if engine.state(c) not in {'ok', 'transport_failure'}][:max_jobs]
        batch = 'budget60_' + engine.now().replace(':', '').replace('.', '_')
        engine.write(engine.OUT / 'batches' / f'{batch}_pending.json',
                     dict(created_at=engine.now(), max_jobs=max_jobs, workers=workers, planned=len(jobs),
                          budget_cny=60, original_budget_cny=40,
                          budget_amendment_sha256=context['amendment_sha256'],
                          cells=[dict(cell_id=c['cell_id'], cell_sha256=c['cell_sha256']) for c in jobs],
                          payload_changes=False, credentials_recorded=False))
        if not jobs:
            return dict(batch=batch, dispatched=0, status='no_pending_authorized_cells', summary=status(context))
        configuration = engine.read_runtime_config(env_file or engine.ROOT / '.env.mainland')
        key = configuration.get('VLM_API_KEY') or configuration.get('DASHSCOPE_API_KEY')
        endpoint = configuration.get('VLM_API_URL', '')
        if endpoint and not endpoint.endswith('/chat/completions'):
            endpoint = endpoint.rstrip('/') + '/chat/completions'
        endpoints = {p['endpoint'] for p in context['plans']}
        if (not key or endpoints != {endpoint} or
                configuration.get('VLM_MODEL', engine.GEN['model']) != engine.GEN['model']):
            raise ValueError('Runtime key missing or endpoint/model differs from frozen original P')
        counts = collections.Counter()
        with amended_runtime_budget():
            client = Budget60Client(endpoint, key, context['amendment_sha256'], context['cells'])
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(client.request, cell): cell for cell in jobs}
                for future in concurrent.futures.as_completed(futures):
                    cell = futures[future]
                    try:
                        outcome = future.result()
                    except Exception as exc:
                        client.halt('runner_error')
                        outcome = 'runner_error'
                        engine.write(engine.OUT / 'runner_errors' / f"{batch}_{cell['cell_id']}.json",
                            dict(cell_id=cell['cell_id'], checked_at=engine.now(), error_type=type(exc).__name__,
                                 budget_amendment_sha256=context['amendment_sha256']))
                    counts[outcome] += 1
                    with client.lock:
                        budget = client.budget_snapshot()
                    engine.write(engine.OUT / 'checkpoint.json', dict(updated_at=engine.now(), batch=batch,
                          planned=len(jobs), completed_futures=sum(counts.values()), counts=dict(counts),
                          budget_cny=60, original_budget_cny=40,
                          reserved_cny=budget['reserved_cny'], stop_reason=client.reason,
                          budget_amendment_sha256=context['amendment_sha256']), replace=True)
                    if sum(counts.values()) % 5 == 0 or sum(counts.values()) == len(jobs):
                        print(engine.json.dumps(dict(batch=batch, finished=sum(counts.values()), planned=len(jobs),
                              counts=dict(counts), budget_cny=60, reserved_cny=budget['reserved_cny'])), flush=True)
            result = dict(batch=batch, completed_at=engine.now(), planned=len(jobs), counts=dict(counts),
                          budget_cny=60, stop_reason=client.reason,
                          budget_amendment_sha256=context['amendment_sha256'], summary=status(context))
        engine.write(engine.OUT / 'batches' / f'{batch}_result.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate')
    sub.add_parser('status')
    running = sub.add_parser('run')
    running.add_argument('--max-jobs', type=int, default=63)
    running.add_argument('--workers', type=int, default=4)
    running.add_argument('--env-file', type=Path, default=engine.ROOT / '.env.mainland')
    args = parser.parse_args()
    result = run(args.max_jobs, args.workers, args.env_file) if args.command == 'run' else globals()[args.command]()
    print(engine.json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
