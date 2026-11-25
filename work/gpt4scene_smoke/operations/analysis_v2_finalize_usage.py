#!/usr/bin/env python3
"""Offline final usage/preservation audit. --write-final is deliberately explicit.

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
    import analysis_v2_resume_budget40 as resume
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


def collect():
    context = resume.load_and_validate()
    plans = context['plans']
    cells = {c['cell_id']: c for p in plans for c in p['cells']}
    starts = {p.name: engine.read(p) for p in (engine.OUT / 'attempt_starts').glob('*.json')}
    attempts = {p.name: engine.read(p) for p in (engine.OUT / 'attempts').glob('*.json')}
    responses = {p.stem: engine.read(p) for p in (engine.OUT / 'responses').glob('*.json')}
    if set(starts) != set(attempts) or set(responses) != set(cells):
        raise ValueError('Final audit requires all1200 terminal cells and no unresolved in-flight dispatch')
    groups = {name: empty_group() for name in ('no_bev', 'frames16', 'thinking')}
    stages = {'original_budget30': empty_group(), 'authorized_budget40': empty_group()}
    totals = empty_group()
    errors = collections.Counter()
    errors_by_config = collections.defaultdict(collections.Counter)
    per_cell = collections.defaultdict(list)
    thinking_reasoning_tokens = []
    for filename, record in sorted(attempts.items()):
        cid, number = record['cell_id'], record['attempt']
        if cid not in cells or filename != f'{cid}_{number}.json' or not 1 <= number <= 4:
            raise ValueError('Unplanned or over-limit request attempt')
        if record.get('cell_sha256') != cells[cid]['cell_sha256'] or starts[filename].get('cell_sha256') != cells[cid]['cell_sha256']:
            raise ValueError('Attempt/start differs from the frozen cell')
        if record['status'] not in {'ok', 'transport_failure'}:
            raise ValueError('Unrecognized terminal attempt status')
        per_cell[cid].append(number)
        if record.get('budget_amendment_sha256'):
            if record['budget_amendment_sha256'] != context['amendment_sha256'] or cid not in context['cells']:
                raise ValueError('A new dispatch is outside the authorized77-cell continuation')
            runtime = 'authorized_budget40'
        else:
            runtime = 'original_budget30'
            if str((engine.OUT / 'attempts' / filename).resolve()) not in context['amendment']['files']:
                raise ValueError('Unannotated post-amendment request attempt')
        for group in (groups[record['config']], stages[runtime], totals):
            add_attempt(group, record)
        if record['status'] != 'ok':
            error = (record.get('http_status'), record.get('error_type'), record.get('error_code'))
            errors[error] += 1
            errors_by_config[record['config']][error] += 1
        if record['config'] == 'thinking' and record['status'] == 'ok':
            value = (record.get('usage') or {}).get('completion_tokens_details', {}).get('reasoning_tokens')
            if integer(value):
                thinking_reasoning_tokens.append(value)
    for cid, numbers in per_cell.items():
        if sorted(numbers) != list(range(1, max(numbers) + 1)):
            raise ValueError('Attempt history contains a gap or duplicate')
    request_paths = {p.stem: p for p in (engine.OUT / 'requests').glob('*.json')}
    if set(request_paths) != set(cells):
        raise ValueError('Final request record set differs from planned cells')
    raw_reasoning_checked = saved_reasoning = nonempty_reasoning = 0
    response_ids = []
    terminal_counts = collections.Counter()
    terminal_by_config = collections.defaultdict(collections.Counter)
    for cid, cell in cells.items():
        response = responses[cid]
        request = engine.read(request_paths[cid])
        if response['status'] not in {'ok', 'transport_failure'} or response.get('cell_sha256') != cell['cell_sha256']:
            raise ValueError('Final response is not a terminal original cell')
        if response['attempts'] != max(per_cell[cid]):
            raise ValueError('An attempt was made after a saved terminal response')
        for key in ('cell_sha256', 'prompt', 'images', 'image_sha256', 'generation'):
            if request.get(key) != cell.get(key):
                raise ValueError('Request metadata differs from frozen original input/prompt/generation')
        terminal_counts[response['status']] += 1
        terminal_by_config[cell['config']][response['status']] += 1
        if response['status'] == 'ok':
            body = attempts[f"{cid}_{response['attempts']}.json"]['response_json']
            answer, reasoning, finish = engine.parse_answer(body)
            if answer != response['answer'] or finish != response['finish_reason']:
                raise ValueError('Final answer was altered or combined with reasoning')
            response_ids.append(response.get('response_id'))
            if cell['config'] == 'thinking':
                saved_reasoning += int('reasoning_content' in response)
                nonempty_reasoning += int(bool(response.get('reasoning_content')))
                if reasoning != response.get('reasoning_content'):
                    raise ValueError('Saved thinking reasoning differs from full raw response')
                raw_reasoning_checked += 1
    for name, group in groups.items():
        group.update(planned_cells=sum(c['config'] == name for c in cells.values()),
                     terminal_responses=dict(terminal_by_config[name]), pending_cells=0,
                     attempted_cells=sum(cells[cid]['config'] == name for cid in per_cell),
                     maximum_attempts_per_cell=max(max(per_cell[cid]) for cid in per_cell if cells[cid]['config'] == name))
        group['error_attempts'] = error_rows(errors_by_config[name])
        finish_group(group)
    for group in stages.values():
        finish_group(group)
    finish_group(totals)
    budget = resume.status(context)
    if (int(round(budget['known_settled_cny'] * 1e6)) != totals['known_nominal_microcny'] or
            int(round(budget['completed_uncertain_reserve_cny'] * 1e6)) != totals['completed_uncertain_reserve_microcny'] or
            budget['inflight_worst_case_cny'] != 0 or budget['budget_exposure_cny'] > 40):
        raise ValueError('Final saved-token accounting disagrees with the40CNY budget guard')
    ledger = engine.read(engine.OUT / 'budget_ledger.json')
    if (ledger.get('budget_cny') != 40 or ledger.get('budget_amendment_sha256') != context['amendment_sha256'] or
            int(round(ledger['budget_exposure_cny'] * 1e6)) != int(round(budget['budget_exposure_cny'] * 1e6))):
        raise ValueError('Final runtime budget ledger is inconsistent')
    cache = {}
    old_checked = check_manifest(engine.read(engine.OUT / 'preserved_old_artifacts.json')['files'], cache)
    provenance_checked = check_manifest(engine.read(engine.OUT / 'input_provenance.json')['files'], cache)
    step1_checked = check_manifest(engine.read(engine.OUT / 'preserved_step1_hashes.json'), cache)
    usage = dict(status='final_terminal_cells', generated_at=engine.now(), by_configuration=groups,
                 by_budget_stage=stages, totals=totals, terminal_cells=dict(terminal_counts), planned_cells=1200,
                 actual_bill='unknown; uncached catalog-rate nominal estimates from saved usage only',
                 missing_attempt_billing='unknown; uncertain completed-attempt upper bounds retained separately',
                 pricing=dict(input_cny_per_million=1, output_cny_per_million=10,
                              reasoning='already included in completion_tokens; not charged twice',
                              cached_input='reported as a prompt subset; cache discounts not applied'),
                 error_attempts=error_rows(errors), thinking_saved_reasoning_records=saved_reasoning,
                 thinking_nonempty_reasoning_records=nonempty_reasoning,
                 thinking_reasoning_tokens_known=sum(thinking_reasoning_tokens),
                 thinking_reasoning_tokens_min=min(thinking_reasoning_tokens) if thinking_reasoning_tokens else None,
                 thinking_reasoning_tokens_max=max(thinking_reasoning_tokens) if thinking_reasoning_tokens else None,
                 final_budget=budget)
    audit = dict(status='complete_with_transport_failures' if terminal_counts['transport_failure'] else 'complete',
                 generated_at=engine.now(), planned_cells=1200, terminal_cells=dict(terminal_counts), pending_cells=0,
                 attempts_started=len(starts), attempts_completed=len(attempts), in_flight=0,
                 maximum_attempts_per_cell=max(max(numbers) for numbers in per_cell.values()),
                 old_artifacts_checked=old_checked, source_provenance_checked=provenance_checked,
                 step1_files_checked=step1_checked, historical_files_changed=0,
                 amended_source_files_checked=len(context['amendment']['files']),
                 prior_terminal_responses_preserved=len(context['amendment']['prior_terminal_responses']),
                 authorized_continuation_cells=77, continuation_states=dict(collections.Counter(
                     responses[cid]['status'] for cid in context['cells'])),
                 new_final_selection=False, thinking_test_calls=0, reference_ceiling_recomputed=False,
                 successful_thinking_raw_reasoning_verified=raw_reasoning_checked,
                 all_successful_response_ids_unique=(None not in response_ids and len(response_ids) == len(set(response_ids))),
                 requests_verified_against_frozen_cell_metadata=len(request_paths),
                 test_pairing_counts={name: terminal_by_config[name]['ok'] for name in ('no_bev', 'frames16')},
                 test_link_failures_excluded=sum(terminal_by_config[name]['transport_failure'] for name in ('no_bev', 'frames16')),
                 manual_terminal_cell_retries=0, generation_changes_after_amendment=False,
                 original_budget_stop_preserved=True, budget_cny=40, budget_exposure_cny=budget['budget_exposure_cny'],
                 budget_amendment_sha256=context['amendment_sha256'],
                 audit_script_sha256=engine.sha(__file__), usage='actual_usage_final.json', statistics='statistics/summary.md')
    return usage, audit


def error_rows(counter):
    return [dict(http_status=key[0], error_type=key[1], error_code=key[2], count=count)
            for key, count in sorted(counter.items(), key=lambda item: str(item[0]))]


def self_test():
    usage = dict(prompt_tokens=6000, completion_tokens=108, total_tokens=6108,
                 completion_tokens_details=dict(reasoning_tokens=102, text_tokens=6),
                 prompt_tokens_details=dict(cached_tokens=5900))
    result = usage_parts(usage)
    assert result['known_nominal_microcny'] == 7080
    assert result['reasoning_tokens'] == 102 and result['final_text_tokens'] == 6
    group = empty_group()
    add_attempt(group, dict(status='ok', attempt=2, usage=usage, reserved_cost_microcny=829760))
    assert group['known_nominal_microcny'] == 7080 and group['completed_uncertain_reserve_microcny'] == 0
    add_attempt(group, dict(status='transport_failure', attempt=3, usage=None, reserved_cost_microcny=829760))
    assert group['known_nominal_microcny'] == 7080 and group['completed_uncertain_reserve_microcny'] == 829760
    assert group['retry_attempts'] == 2 and group['missing_usage'] == 1
    assert usage_parts(dict(prompt_tokens=6000)) is None
    try:
        usage_parts(dict(prompt_tokens=1, completion_tokens=4, total_tokens=5,
                         completion_tokens_details=dict(reasoning_tokens=4, text_tokens=1)))
    except ValueError:
        pass
    else:
        raise AssertionError('Bad token decomposition was not rejected')
    return dict(self_test='passed', api_called=False, files_written=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-final', action='store_true')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        print(json.dumps(self_test()))
        return
    usage, audit = collect()
    if args.write_final:
        engine.write(engine.OUT / 'actual_usage_final.json', usage)
        engine.write(engine.OUT / 'execution_audit_final.json', audit)
    print(json.dumps(dict(written=args.write_final, status=audit['status'], totals=usage['totals'],
                          final_budget=usage['final_budget'], old_artifacts_checked=audit['old_artifacts_checked']),
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
