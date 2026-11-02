#!/usr/bin/env python3
"""Offline three-stage usage audit. Writes require explicit final/stop flags.

No request function, credential loader, original annotation, scorer or reference
ceiling computation is invoked. Existing snapshots and statistics are read-only.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_previous_bytecode = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    import analysis_v2_resume_budget60 as resume
finally:
    sys.dont_write_bytecode = _previous_bytecode
engine = resume.engine


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def usage_parts(usage):
    if not isinstance(usage, dict) or not all(integer(usage.get(k)) for k in ('prompt_tokens', 'completion_tokens')):
        return None
    inputs, outputs = usage['prompt_tokens'], usage['completion_tokens']
    if 'total_tokens' in usage and usage['total_tokens'] != inputs + outputs:
        raise ValueError('Provider total token usage does not equal prompt+completion')
    output_detail = usage.get('completion_tokens_details') or {}
    input_detail = usage.get('prompt_tokens_details') or {}
    reasoning = output_detail.get('reasoning_tokens')
    text = output_detail.get('text_tokens')
    if integer(reasoning) and reasoning > outputs:
        raise ValueError('Reasoning tokens exceed completion tokens')
    if integer(reasoning) and integer(text) and reasoning + text != outputs:
        raise ValueError('Reasoning+text details do not equal total completion tokens')
    return dict(input_tokens=inputs, output_tokens=outputs, total_tokens=inputs + outputs,
                reasoning_tokens=reasoning if integer(reasoning) else 0,
                final_text_tokens=text if integer(text) else 0,
                cached_input_tokens=input_detail.get('cached_tokens') if integer(input_detail.get('cached_tokens')) else 0,
                reasoning_detail_known=int(integer(reasoning)), final_text_detail_known=int(integer(text)),
                known_nominal_microcny=inputs + 10 * outputs)


def empty_group():
    return dict(attempts=0, ok_attempts=0, failed_attempts=0, retry_attempts=0,
                input_tokens=0, output_tokens=0, total_tokens=0, reasoning_tokens=0,
                final_text_tokens=0, cached_input_tokens=0, reasoning_detail_known=0,
                final_text_detail_known=0, known_nominal_microcny=0, missing_usage=0,
                completed_uncertain_reserve_microcny=0, original_reserve_microcny=0,
                latency_seconds=0.)


def add_attempt(group, record):
    group['attempts'] += 1
    group['ok_attempts' if record['status'] == 'ok' else 'failed_attempts'] += 1
    group['retry_attempts'] += int(record['attempt'] > 1)
    group['latency_seconds'] += record.get('latency_seconds', 0.)
    original = record.get('original_reserve_microcny', record['reserved_cost_microcny'])
    group['original_reserve_microcny'] += original
    known, uncertain = engine.settlement(record, original)
    group['completed_uncertain_reserve_microcny'] += uncertain
    tokens = usage_parts(record.get('usage'))
    if tokens is None:
        group['missing_usage'] += 1
    else:
        if known != tokens['known_nominal_microcny']:
            raise ValueError('Usage arithmetic differs from frozen engine settlement')
        for name, value in tokens.items():
            group[name] += value


def finish_group(group):
    group['known_nominal_cny'] = group['known_nominal_microcny'] / 1e6
    group['completed_uncertain_reserve_cny'] = group['completed_uncertain_reserve_microcny'] / 1e6
    group['budget_exposure_cny'] = group['known_nominal_cny'] + group['completed_uncertain_reserve_cny']
    group['mean_latency_seconds'] = group['latency_seconds'] / group['attempts'] if group['attempts'] else None
    return group


def check_manifest(files, cache):
    changes = []
    for name, digest in files.items():
        path = Path(name)
        if not path.is_absolute():
            path = ROOT / path
        path = path.resolve()
        if path.name.startswith('.env') or path == (ROOT / 'data/annotation/scanqa_val.json').resolve():
            raise ValueError('Audit manifest includes a prohibited credential/original annotation path')
        key = str(path)
        if key not in cache:
            cache[key] = engine.sha(path) if path.is_file() else None
        if cache[key] != digest:
            changes.append(key)
    if changes:
        raise ValueError(f'Preservation check found{len(changes)} changed/missing files')
    return len(files)


def error_rows(counter):
    return [dict(http_status=k[0], error_type=k[1], error_code=k[2], count=n)
            for k, n in sorted(counter.items(), key=lambda item: str(item[0]))]


def classify_stage(record, current_sha, earlier_sha):
    tag = record.get('budget_amendment_sha256')
    if not tag:
        return 'original_budget30'
    if tag == earlier_sha:
        return 'authorized_budget40'
    if tag == current_sha:
        return 'authorized_budget60'
    raise ValueError('Unknown budget amendment tag on a recorded dispatch')


def serialized_request(cell, image_cache):
    """Reproduce the frozen engine byte-for-byte without dispatching anything."""
    import base64
    content = []
    for path in cell['images']:
        if path not in image_cache:
            image_cache[path] = 'data:image/jpeg;base64,' + base64.b64encode(Path(path).read_bytes()).decode('ascii')
        content.append(dict(type='image_url', image_url=dict(url=image_cache[path])))
    content.append(dict(type='text', text=cell['prompt']))
    return json.dumps(dict(cell['generation'], messages=[dict(role='user', content=content)]),
                      ensure_ascii=False).encode('utf-8')


def collect(mode='auto'):
    """Compute facts only after the caller has observed a quiescent ended batch."""
    context = resume.load_and_validate()  # The60 validator also protects all old40 logs.
    plans = context['plans']
    cells = {c['cell_id']: c for p in plans for c in p['cells']}
    starts_paths = {p.name: p for p in (engine.OUT / 'attempt_starts').glob('*.json')}
    attempt_paths = {p.name: p for p in (engine.OUT / 'attempts').glob('*.json')}
    if set(starts_paths) != set(attempt_paths):
        raise ValueError('Audit requires no unresolved in-flight dispatch')
    starts = {n: engine.read(p) for n, p in starts_paths.items()}
    attempts = {n: engine.read(p) for n, p in attempt_paths.items()}
    responses = {p.stem: engine.read(p) for p in (engine.OUT / 'responses').glob('*.json')}
    states = {cid: engine.state(c) for cid, c in cells.items()}
    if set(states.values()) - {'ok', 'transport_failure', 'pending'}:
        raise ValueError('Unresolved or inconsistent cell prevents a final/stop snapshot')
    complete = all(value in {'ok', 'transport_failure'} for value in states.values())
    if mode == 'auto':
        mode = 'final' if complete else 'budget_stop'
    if mode not in {'final', 'budget_stop'}:
        raise ValueError('Unsupported audit mode')
    if mode == 'final' and (not complete or set(responses) != set(cells)):
        raise ValueError('Final output requires all1200 planned cells terminal')
    if mode == 'budget_stop' and complete:
        raise ValueError('All cells are terminal; use final rather than incomplete-stop output')
    old40_path = engine.OUT / 'budget_amendment_40.json'
    old40_sha = engine.sha(old40_path)
    old40_cells = {x['cell_id'] for x in engine.read(old40_path)['pending_cells']}
    protected_sources = {resume.resolve_source(name) for name in context['amendment']['files']}
    if old40_path.resolve() not in protected_sources:
        raise ValueError('The old40 amendment must be protected by the new60 source manifest')
    groups = {name: empty_group() for name in ('no_bev', 'frames16', 'thinking')}
    stages = {name: empty_group() for name in ('original_budget30', 'authorized_budget40', 'authorized_budget60')}
    totals = empty_group()
    errors = collections.Counter()
    config_errors = collections.defaultdict(collections.Counter)
    per_cell = collections.defaultdict(list)
    reasoning_values = []
    for filename, record in sorted(attempts.items()):
        cid, number = record['cell_id'], record['attempt']
        if cid not in cells or filename != f'{cid}_{number}.json' or not 1 <= number <= 4:
            raise ValueError('Unplanned dispatch or original four-attempt limit exceeded')
        cell = cells[cid]
        for item in (starts[filename], record):
            if any(item.get(k) != cell[k] for k in ('cell_id', 'cell_sha256', 'config', 'phase', 'stage', 'scene_id', 'qid')):
                raise ValueError('Recorded attempt differs from its frozen cell')
        if record['status'] not in {'ok', 'transport_failure'}:
            raise ValueError('Attempt lacks a supported terminal status')
        runtime = classify_stage(record, context['amendment_sha256'], old40_sha)
        if classify_stage(starts[filename], context['amendment_sha256'], old40_sha) != runtime:
            raise ValueError('Start/attempt budget amendment tags differ')
        if runtime == 'authorized_budget60':
            if cid not in context['cells'] or record.get('budget_cny') != 60 or starts[filename].get('budget_cny') != 60:
                raise ValueError('New dispatch is outside the authorized63 cells/60CNY metadata')
        else:
            if starts_paths[filename].resolve() not in protected_sources or attempt_paths[filename].resolve() not in protected_sources:
                raise ValueError('A prior30/40 attempt was not in the protected source manifest')
            if runtime == 'authorized_budget40' and cid not in old40_cells:
                raise ValueError('A prior40 dispatch lies outside its original77-cell scope')
        per_cell[cid].append(number)
        for group in (groups[cell['config']], stages[runtime], totals):
            add_attempt(group, record)
        if record['status'] != 'ok':
            key = (record.get('http_status'), record.get('error_type'), record.get('error_code'))
            errors[key] += 1
            config_errors[cell['config']][key] += 1
        if cell['config'] == 'thinking' and record['status'] == 'ok':
            value = (record.get('usage') or {}).get('completion_tokens_details', {}).get('reasoning_tokens')
            if integer(value):
                reasoning_values.append(value)
    for cid, numbers in per_cell.items():
        if sorted(numbers) != list(range(1, max(numbers) + 1)):
            raise ValueError('Attempt history has gaps/duplicates')
    request_paths = {p.stem: p for p in (engine.OUT / 'requests').glob('*.json')}
    if not set(per_cell) <= set(request_paths) <= set(cells):
        raise ValueError('Request metadata lacks a dispatched cell or contains an unplanned cell')
    constructed_only = sorted(set(request_paths) - set(per_cell))
    image_cache = {}
    for cid, path in request_paths.items():
        request = engine.read(path)
        cell = cells[cid]
        if any(request.get(k) != cell.get(k) for k in ('cell_sha256', 'prompt', 'images', 'image_sha256', 'generation')):
            raise ValueError('Request metadata differs from frozen input/prompt/generation')
        body = serialized_request(cell, image_cache)
        if engine.hashlib.sha256(body).hexdigest() != request['request_body_sha256'] or len(body) != request['request_bytes']:
            raise ValueError('Serialized payload does not match the saved original request fingerprint')
    image_cache.clear()
    config_states = collections.defaultdict(collections.Counter)
    for cid, state in states.items():
        config_states[cells[cid]['config']][state] += 1
    terminal_counts = collections.Counter()
    saved_reasoning = nonempty_reasoning = checked_reasoning = 0
    response_ids = []
    for cid, response in responses.items():
        cell = cells[cid]
        if response.get('status') not in {'ok', 'transport_failure'} or response.get('cell_sha256') != cell['cell_sha256']:
            raise ValueError('Response is not a terminal original cell')
        if response['attempts'] != max(per_cell[cid]):
            raise ValueError('A later attempt followed a terminal response')
        terminal_counts[response['status']] += 1
        if response['status'] == 'ok':
            record = attempts[f"{cid}_{response['attempts']}.json"]
            answer, reasoning, finish = engine.parse_answer(record['response_json'])
            if response['answer'] != answer or response['finish_reason'] != finish:
                raise ValueError('Final answer differs from raw API final content')
            response_ids.append(response.get('response_id'))
            if cell['config'] == 'thinking':
                if response.get('reasoning_content') != reasoning:
                    raise ValueError('Raw reasoning was altered or combined with final answer')
                saved_reasoning += int('reasoning_content' in response)
                nonempty_reasoning += int(bool(reasoning))
                checked_reasoning += 1
    for name, group in groups.items():
        group.update(planned_cells=sum(c['config'] == name for c in cells.values()),
                     terminal_responses={k: n for k, n in config_states[name].items() if k != 'pending'},
                     pending_cells=config_states[name]['pending'],
                     attempted_cells=sum(cells[cid]['config'] == name for cid in per_cell),
                     maximum_attempts_per_cell=max(max(per_cell[cid]) for cid in per_cell if cells[cid]['config'] == name),
                     error_attempts=error_rows(config_errors[name]))
        if group['retry_attempts'] != group['attempts'] - group['attempted_cells']:
            raise ValueError('Retry count differs from original cumulative attempt numbering')
        finish_group(group)
    for group in stages.values():
        finish_group(group)
    finish_group(totals)
    if (stages['original_budget30']['attempts'] != 1287 or stages['authorized_budget40']['attempts'] != 25 or
            stages['authorized_budget40']['ok_attempts'] != 13 or stages['authorized_budget40']['failed_attempts'] != 12):
        raise ValueError('Historical30/40 attempt stage counts changed')
    budget = resume.status(context)
    if (budget['budget_cny'] != 60 or budget['inflight_worst_case_cny'] != 0 or
            round(budget['known_settled_cny'] * 1e6) != totals['known_nominal_microcny'] or
            round(budget['completed_uncertain_reserve_cny'] * 1e6) != totals['completed_uncertain_reserve_microcny'] or
            budget['budget_exposure_cny'] > 60):
        raise ValueError('Saved usage disagrees with the current60CNY rolling guard')
    ledger = engine.read(engine.OUT / 'budget_ledger.json')
    if (ledger.get('budget_cny') != 60 or ledger.get('inflight_attempts') != 0 or
            ledger.get('budget_amendment_sha256') != context['amendment_sha256'] or
            round(ledger['budget_exposure_cny'] * 1e6) != round(budget['budget_exposure_cny'] * 1e6)):
        raise ValueError('Final runtime budget ledger differs from saved attempts')
    cache = {}
    old_checked = check_manifest(engine.read(engine.OUT / 'preserved_old_artifacts.json')['files'], cache)
    provenance_checked = check_manifest(engine.read(engine.OUT / 'input_provenance.json')['files'], cache)
    step1_checked = check_manifest(engine.read(engine.OUT / 'preserved_step1_hashes.json'), cache)
    pending = []
    for cid, cell in context['cells'].items():
        if states[cid] == 'pending':
            numbers = sorted(per_cell.get(cid, []))
            pending.append(dict(cell_id=cid, scene_id=cell['scene_id'], qid=cell['qid'],
                cell_sha256=cell['cell_sha256'], state='pending', attempts_started=len(numbers),
                attempts_completed=len(numbers), attempt_numbers=numbers,
                next_attempt=max(numbers) + 1 if numbers else 1, request_constructed=cid in request_paths))
    continuation = dict(collections.Counter(states[cid] for cid in context['cells']))
    tag = 'final' if mode == 'final' else 'budget60_stop'
    usage = dict(status='final_terminal_cells' if complete else 'budget60_stop_not_final', generated_at=engine.now(),
        by_configuration=groups, by_budget_stage=stages, totals=totals, planned_cells=1200,
        terminal_cells=dict(terminal_counts), pending_cells=len(pending),
        actual_bill='unknown; uncached catalog-rate estimates from saved usage only',
        missing_attempt_billing='unknown; retained conservative upper bounds are not verified charges',
        pricing=dict(input_cny_per_million=1, output_cny_per_million=10,
            reasoning='already included in completion_tokens; never billed twice here',
            cached_input='a subset of prompt_tokens; no cache discount applied to nominal estimate'),
        error_attempts=error_rows(errors), thinking_saved_reasoning_records=saved_reasoning,
        thinking_nonempty_reasoning_records=nonempty_reasoning,
        thinking_reasoning_tokens_known=sum(reasoning_values),
        thinking_reasoning_tokens_min=min(reasoning_values) if reasoning_values else None,
        thinking_reasoning_tokens_max=max(reasoning_values) if reasoning_values else None,
        budget=budget, budget_amendment_sha256=context['amendment_sha256'],
        usage_audit_script_sha256=engine.sha(__file__))
    audit = dict(status=('complete_with_transport_failures' if terminal_counts['transport_failure'] else 'complete')
        if complete else 'budget60_stopped_thinking_incomplete', generated_at=engine.now(),
        planned_cells=1200, terminal_cells=dict(terminal_counts), pending_cells=len(pending),
        attempts_started=len(starts), attempts_completed=len(attempts), in_flight=0,
        maximum_attempts_per_cell=max(max(numbers) for numbers in per_cell.values()),
        old_artifacts_checked=old_checked, source_provenance_checked=provenance_checked,
        step1_files_checked=step1_checked, historical_files_changed=0,
        amended_source_files_checked=len(context['amendment']['files']),
        prior_terminal_responses_preserved=len(context['amendment']['prior_terminal_responses']),
        authorized_continuation_cells=63, continuation_states=continuation,
        new_final_selection=False, thinking_test_calls=0, reference_ceiling_recomputed=False,
        successful_thinking_raw_reasoning_verified=checked_reasoning,
        all_successful_response_ids_unique=(None not in response_ids and len(response_ids) == len(set(response_ids))),
        requests_verified_against_frozen_cell_metadata=len(request_paths),
        serialized_payload_fingerprints_verified=len(request_paths), dispatched_cells=len(per_cell),
        constructed_without_dispatch=constructed_only,
        test_pairing_counts={name: config_states[name]['ok'] for name in ('no_bev', 'frames16')},
        test_link_failures_excluded=sum(config_states[name]['transport_failure'] for name in ('no_bev', 'frames16')),
        thinking_link_failures_excluded=config_states['thinking']['transport_failure'],
        manual_terminal_cell_retries=0, generation_changes_after_amendment=False,
        original_budget30_and_budget40_stops_preserved=True,
        budget_cny=60, budget_exposure_cny=budget['budget_exposure_cny'],
        budget_amendment_sha256=context['amendment_sha256'],
        usage=f'actual_usage_{tag}.json', statistics='statistics/summary.md',
        statistics_scope='all conditions may be analyzed separately after complete200 thinking terminals'
            if complete else 'completed test no_bev/frames16 only',
        thinking_effect_statistics_generated_by_this_audit=False,
        audit_script_sha256=engine.sha(__file__))
    snapshot = None
    if mode == 'budget_stop':
        guard_path = engine.OUT / 'budget60_stop.json'
        guard = engine.read(guard_path)
        reserve = engine.reserve_microcny(dict(engine.GEN, enable_thinking=True))
        exposure = round(budget['budget_exposure_cny'] * 1e6)
        if (guard.get('budget_cny') != 60 or guard.get('budget_amendment_sha256') != context['amendment_sha256'] or
                guard.get('dispatched') is not False or exposure + reserve <= 60_000_000):
            raise ValueError('No verified60CNY stop or next call remains affordable')
        snapshot = dict(recorded_at=engine.now(), reason='authorized60CNY rolling guard; next worst-case attempt exceeds it',
            status=budget, thinking_unfinished=pending, thinking_unfinished_count=len(pending),
            thinking_unfinished_previously_attempted=sum(p['attempts_started'] > 0 for p in pending),
            thinking_unstarted=sum(p['attempts_started'] == 0 for p in pending),
            continuation_states=continuation, authorized_continuation_cells=63,
            budget_cny=60, in_flight=0, new_calls_affordable_under_current_guard=False,
            next_attempt_worst_reservation_cny=reserve / 1e6,
            next_attempt_exposure_if_admitted_cny=(exposure + reserve) / 1e6,
            constructed_request_records=len(request_paths), dispatched_cells=len(per_cell),
            constructed_without_dispatch=constructed_only, budget_amendment_sha256=context['amendment_sha256'],
            runtime_stop_file=guard_path.name, runtime_stop_sha256=engine.sha(guard_path),
            thinking_effect_statistics_generated=False, original_budget30_and_budget40_stops_preserved=True)
        audit.update(budget_snapshot='budget60_stop_snapshot.json',
                     next_attempt_exposure_if_admitted_cny=(exposure + reserve) / 1e6,
                     new_calls_affordable_under_current_guard=False)
    return usage, audit, snapshot


def self_test():
    usage = dict(prompt_tokens=6000, completion_tokens=108, total_tokens=6108,
        completion_tokens_details=dict(reasoning_tokens=102, text_tokens=6),
        prompt_tokens_details=dict(cached_tokens=5900))
    parts = usage_parts(usage)
    assert parts['known_nominal_microcny'] == 7080 and parts['reasoning_tokens'] == 102
    group = empty_group()
    add_attempt(group, dict(status='ok', attempt=2, usage=usage, reserved_cost_microcny=829760))
    add_attempt(group, dict(status='transport_failure', attempt=3, usage=None, reserved_cost_microcny=829760))
    assert group['known_nominal_microcny'] == 7080 and group['completed_uncertain_reserve_microcny'] == 829760
    assert group['retry_attempts'] == 2 and group['missing_usage'] == 1
    assert classify_stage({}, 'new60', 'old40') == 'original_budget30'
    assert classify_stage({'budget_amendment_sha256': 'old40'}, 'new60', 'old40') == 'authorized_budget40'
    assert classify_stage({'budget_amendment_sha256': 'new60'}, 'new60', 'old40') == 'authorized_budget60'
    try:
        classify_stage({'budget_amendment_sha256': 'unknown'}, 'new60', 'old40')
    except ValueError:
        pass
    else:
        raise AssertionError('Unknown amendment was accepted')
    cell = dict(images=[], prompt='Test?', generation=dict(engine.GEN, enable_thinking=True))
    payload = serialized_request(cell, {})
    expected = json.dumps(dict(cell['generation'], messages=[dict(role='user', content=[dict(type='text', text='Test?')])]), ensure_ascii=False).encode('utf-8')
    assert payload == expected and b'thinking_budget' not in payload
    assert usage_parts(dict(prompt_tokens=6000)) is None
    try:
        usage_parts(dict(prompt_tokens=1, completion_tokens=4, total_tokens=5,
                         completion_tokens_details=dict(reasoning_tokens=4, text_tokens=1)))
    except ValueError:
        pass
    else:
        raise AssertionError('Bad token decomposition accepted')
    return dict(self_test='passed', api_called=False, scoring_called=False, files_written=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument('--write-final', action='store_true')
    outputs.add_argument('--write-budget-stop', action='store_true')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        print(json.dumps(self_test()))
        return
    mode = 'final' if args.write_final else 'budget_stop' if args.write_budget_stop else 'auto'
    with engine.runner_lock():
        usage, audit, snapshot = collect(mode)
        written = []
        if args.write_final:
            for name, value in [('actual_usage_final.json', usage), ('execution_audit_final.json', audit)]:
                engine.write(engine.OUT / name, value)
                written.append(name)
        elif args.write_budget_stop:
            for name, value in [('actual_usage_budget60_stop.json', usage),
                                ('budget60_stop_snapshot.json', snapshot),
                                ('execution_audit_budget60_stop.json', audit)]:
                engine.write(engine.OUT / name, value)
                written.append(name)
    print(json.dumps(dict(written=written, status=audit['status'], totals=usage['totals'], budget=usage['budget'],
        old_artifacts_checked=audit['old_artifacts_checked'], payloads_verified=audit['serialized_payload_fingerprints_verified']),
        ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()


