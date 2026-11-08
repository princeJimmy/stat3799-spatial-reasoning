"""Ordered one-request-per-model availability selection; never reads references.

Existing model-check records remain immutable. Each new dispatch reserves CNY1,
and the earlier CNY2 exposure is deducted from the same CNY30 total allowance.
All returned usage is retained; pricing must be verified before the benchmark.
"""
import argparse
from datetime import date
import importlib.util
import json
from pathlib import Path
import re

import vsi_v3_model_check as prior
import vsi_v1_scoring as scoring

ROOT, OUT = prior.ROOT, prior.OUT
PRIVATE = OUT/'local_data/model_selection'
PUBLIC = OUT/'model_selection'
CANDIDATES = ('qwen2.5-vl-72b-instruct', 'qwen-vl-max-latest',
              'qwen3-vl-235b-a22b-instruct', 'qwen3-vl-flash')
BUDGET_MICROCNY = 30_000_000
RESERVE_MICROCNY = 1_000_000
spec = importlib.util.spec_from_file_location('_vsi_v3_selection_engine', ROOT/'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.OUT = PRIVATE
engine.INPUT_UPPER = 262_144
engine.known_usage_microcny = lambda usage: None
read, sha, immutable = prior.read, prior.sha, prior.immutable


def resolve_model(candidate, available):
    prefix = candidate.removesuffix('-latest')
    versions = []
    for model in available:
        suffix = model.removeprefix(prefix+'-')
        if model.startswith(prefix+'-') and re.fullmatch(r'\d{4}-\d{2}-\d{2}', suffix):
            try:
                date.fromisoformat(suffix)
            except ValueError:
                continue
            versions.append(model)
    return max(versions) if versions else candidate


def generation(candidate, model):
    value = dict(model=model, temperature=0, top_p=1, max_tokens=256)
    if candidate == 'qwen3-vl-flash':
        value['enable_thinking'] = False
    return value


def freeze():
    previous, _ = prior.load_plan()
    original = previous['cells'][0]
    catalog = read(OUT/'available_models.json')
    options = read(prior.old_inputs.LOCAL/'questions.json')['pilot']
    row = next(r for r in options if r['id'] == original['qid'])
    if 'ground_truth' in row or 'ground_truth' in original:
        raise ValueError('Reference entered model selection')
    prior_ledger = read(OUT/'budget_ledger.json')
    prior_exposure = round(prior_ledger['budget_exposure_cny']*1_000_000)
    if prior_exposure + len(CANDIDATES)*RESERVE_MICROCNY > BUDGET_MICROCNY:
        raise ValueError('Candidate reservation would exceed the total CNY30 budget')
    sources = dict(previous['sources'])
    for path in (ROOT/'vsi_v3_select_model.py', ROOT/'test_vsi_v3_select_model.py',
                 ROOT/'vsi_v1_scoring.py', OUT/'available_models.json', OUT/'budget_ledger.json',
                 OUT/'MODEL_CHECK_PLAN.json', OUT/'MODEL_CHECK_PLAN.sha256.json'):
        sources[str(path)] = sha(path)
    cells = []
    for index, candidate in enumerate(CANDIDATES, 1):
        model = resolve_model(candidate, catalog.get('models', []))
        cell = {k:v for k,v in original.items() if k != 'cell_sha256'}
        cell.update(cell_id=f'model_selection_{index:02d}_{model}_{original["qid"]}',
                    stage='model_selection', phase='model_selection', candidate=candidate,
                    priority=index, generation=generation(candidate, model), options=row['options'],
                    reserved_cost_microcny=RESERVE_MICROCNY)
        cell['cell_sha256'] = engine.canonical_sha(cell)
        cells.append(cell)
    plan = dict(created_at=engine.now(), sources=sources, cells=cells, endpoint=previous['endpoint'],
                original_pilot_cell=previous['original_pilot_cell'], budget_cny=30,
                prior_exposure_microcny=prior_exposure, reserve_per_attempt_microcny=RESERVE_MICROCNY,
                candidate_priority=list(CANDIDATES), max_attempts_per_candidate=1,
                acceptance='HTTP200, nonempty normally parsed answer, finish_reason=stop, no API error',
                model_selection_uses_accuracy=False, selection_uses_ground_truth=False,
                dated_model_rule='Newest ISO-date suffix found in GET /models for the same candidate family',
                prior_records_preserved=True)
    immutable(PRIVATE/'plan.json', plan)
    public = dict(plan, cells=[{k:v for k,v in c.items() if k not in ('prompt','options')} for c in cells],
                  private_plan_sha256=sha(PRIVATE/'plan.json'))
    immutable(OUT/'MODEL_SELECTION_PLAN.json', public)
    immutable(OUT/'MODEL_SELECTION_PLAN.sha256.json', dict(sha256=sha(OUT/'MODEL_SELECTION_PLAN.json')))


def load_plan():
    if sha(OUT/'MODEL_SELECTION_PLAN.json') != read(OUT/'MODEL_SELECTION_PLAN.sha256.json')['sha256']:
        raise ValueError('Public selection plan changed')
    public = read(OUT/'MODEL_SELECTION_PLAN.json')
    if sha(PRIVATE/'plan.json') != public['private_plan_sha256']:
        raise ValueError('Private selection plan changed')
    plan = read(PRIVATE/'plan.json')
    guard = prior.old_runtime.FrozenGuard(plan['sources'])
    guard.verify()
    for c in plan['cells']:
        guard.verify(zip(c['images'], c['image_sha256'], strict=True))
        if len(c['images']) != 32 or 'ground_truth' in c:
            raise ValueError('Invalid selection input')
        if engine.canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'}) != c['cell_sha256']:
            raise ValueError('Selection cell changed')
    return plan, guard


class OneRequestClient(engine.Client):
    def __init__(self, endpoint, key, guard):
        super().__init__(endpoint, key)
        self.guard = guard

    def admit(self, cell, number, request_file):
        if number != 1:
            raise RuntimeError('Candidate may be sent only once')
        self.guard.verify(zip(cell['images'], cell['image_sha256'], strict=True))
        return super().admit(cell, number, request_file)

    def settle(self, cell, number, record):
        record['engine_retry_eligibility_before_one_call_rule'] = record.get('retry_allowed')
        record['retry_allowed'] = False
        record['one_request_per_candidate'] = True
        super().settle(cell, number, record)
        self.halt('one_request_per_candidate_complete')

    def request(self, cell):
        state = engine.state(cell)
        if state in ('unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'):
            raise RuntimeError('Unresolved prior attempt; preserve and do not resend')
        result = super().request(cell)
        _, path = engine.attempt_paths(cell['cell_id'], 1)
        if path.exists():
            # An HTTP/transport retry branch in the old engine may return before
            # finish after halt(). Assemble only from its saved completed attempt.
            return self.finish(cell, read(path), 1)
        return result


def outcome(cell, attempt):
    body = attempt.get('response_json') or {}
    if not isinstance(body, dict):
        body = {}
    parsed = scoring.parsed_answer(attempt.get('answer') or '', cell['question_type'], cell['options'])
    passed = (attempt.get('http_status') == 200 and attempt.get('status') == 'ok'
              and parsed is not None and attempt.get('finish_reason') == 'stop' and not body.get('error'))
    return dict(candidate=cell['candidate'], requested_model=cell['generation']['model'], priority=cell['priority'],
                cell_id=cell['cell_id'], http_status=attempt.get('http_status'), status=attempt.get('status'),
                error=body.get('error'), error_type=attempt.get('error_type'),
                error_message=attempt.get('error_message'), usage=attempt.get('usage'), returned_model=body.get('model'),
                answer=attempt.get('answer'), parsed_answer=parsed, finish_reason=attempt.get('finish_reason'),
                images_sent=len(cell['images']), passed=passed, latency_seconds=attempt.get('latency_seconds'),
                correctness_checked=False)


def export(plan):
    for folder in ('attempt_starts', 'attempts'):
        for path in (PRIVATE/folder).glob('*.json'):
            immutable(PUBLIC/folder/path.name, read(path))
    for path in (PRIVATE/'responses').glob('*.json'):
        row = {k:v for k,v in read(path).items() if k not in ('prompt','options')}
        row['private_response_sha256'] = sha(path)
        immutable(PUBLIC/'responses'/path.name, row)
    if (PRIVATE/'budget_ledger.json').exists():
        current = read(PRIVATE/'budget_ledger.json')
        ledger = dict(updated_at=current['updated_at'], budget_cny=30,
                      prior_probe_exposure_cny=plan['prior_exposure_microcny']/1e6,
                      new_probe_exposure_cny=current['budget_exposure_cny'],
                      total_exposure_cny=(plan['prior_exposure_microcny']/1e6+current['budget_exposure_cny']),
                      new_attempts=current['attempts_started'], prior_attempts=2,
                      actual_cost_cny=None, price_status='unverified; usage preserved, CNY1 per attempt reserved',
                      inflight_attempts=current['inflight_attempts'])
        PUBLIC.mkdir(exist_ok=True)
        (PUBLIC/'budget_ledger.json').write_text(json.dumps(ledger, ensure_ascii=False, indent=2)+'\n')


def run():
    with engine.runner_lock():
        plan, guard = load_plan()
        engine.BUDGET_MICROCNY = BUDGET_MICROCNY-plan['prior_exposure_microcny']
        endpoint, key = prior.old_runtime.config()
        if endpoint != plan['endpoint']:
            raise ValueError('Endpoint changed')
        rows = []
        for cell in plan['cells']:
            path = PUBLIC/'outcomes'/f'{cell["priority"]:02d}.json'
            if path.exists():
                row = read(path)
            else:
                client = OneRequestClient(endpoint, key, guard)
                try:
                    client.request(cell)
                finally:
                    export(plan)
                _, attempt = engine.attempt_paths(cell['cell_id'],1)
                if not attempt.exists():
                    raise RuntimeError('No completed attempt; stop without resending')
                row = outcome(cell,read(attempt))
                immutable(path,row)
            rows.append(row)
            print(json.dumps(row,ensure_ascii=False),flush=True)
            if row['passed']:
                break
        selected = rows[-1]['requested_model'] if rows[-1]['passed'] else None
        result = dict(at=engine.now(),selected=selected,outcomes=rows,formal_requests=0,
                      priority_only=True,scored_questions=0,ground_truth_read=False,
                      stopped_after_first_eligible_model=selected is not None,
                      all_candidates_unavailable=selected is None and len(rows)==4)
        immutable(OUT/'model_selection.json',result)
        print(json.dumps(dict(selected=selected,attempted=len(rows),formal_requests=0)),flush=True)
        return result


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('freeze','validate','run'))
    args=parser.parse_args()
    if args.action=='freeze':
        freeze(); print('Selection plan frozen; zero requests sent.')
    elif args.action=='validate':
        load_plan(); print('Selection code, inputs and prior budget SHA256 verified; zero requests sent.')
    else:
        run()
