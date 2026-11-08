"""Stage-0 availability checks only; exact v2 PILOT prompt and 32 input bytes.

No formal test requests or annotations are opened. Availability checks are not
benchmark results. The current list price is not yet verified, so each dispatched
attempt retains a CNY 1 conservative reservation (even if usage is returned).
This reuses the isolated existing request/retry/checkpoint engine, not its price.
"""
import argparse
import importlib.util
import json
from pathlib import Path

import vsi_v2_inputs as old_inputs
import vsi_v2_runtime as old_runtime

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/vsi_v3'
PRIVATE = OUT / 'local_data/model_check'
MODELS = ('qwen-vl-max-2025-08-13', 'qwen-vl-max')
BUDGET_MICROCNY = 30_000_000
RESERVE_MICROCNY = 1_000_000
spec = importlib.util.spec_from_file_location('_vsi_v3_model_check_engine', ROOT / 'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.OUT = PRIVATE
engine.BUDGET_MICROCNY = BUDGET_MICROCNY
engine.INPUT_UPPER = 131_072
# Prices must be established before a benchmark run; never claim zero charges
# merely because no usage was returned. Keep the entire per-attempt reservation.
engine.known_usage_microcny = lambda usage: None
read, sha = engine.read, engine.sha


def immutable(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if read(path) != value:
            raise ValueError('Existing model-check record differs: ' + str(path))
    else:
        with path.open('x') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n')


def probe_cell(original, model):
    if original['stage'] != 'pilot' or original['config'] != 'M_N_32' or len(original['images']) != 32:
        raise ValueError('Capability check must use one complete 32-image PILOT cell')
    if model not in MODELS or 'ground_truth' in original:
        raise ValueError('Invalid probe model or reference leakage')
    cell = {k: v for k, v in original.items() if k != 'cell_sha256'}
    cell.update(cell_id=f'capability_{model}_{original["qid"]}', stage='capability', phase='capability',
                generation=dict(model=model, temperature=0, top_p=1, max_tokens=256),
                reserved_cost_microcny=RESERVE_MICROCNY)
    cell['cell_sha256'] = engine.canonical_sha(cell)
    return cell


def freeze():
    old = old_inputs.load_plan('pilot')
    original = next(c for c in old['cells'] if c['config'] == 'M_N_32')
    endpoint, _ = old_runtime.config()
    if endpoint != old['endpoint']:
        raise ValueError('Endpoint differs from vsi_v2')
    sources = dict(old['sources'])
    for name in ('vsi_v3_model_check.py', 'test_vsi_v3_model_check.py'):
        sources[str(ROOT / name)] = sha(ROOT / name)
    for path in (ROOT/'results/vsi_v2/pilot_request_plan.json',
                 ROOT/'results/vsi_v2/pilot_request_plan.sha256.json',
                 old_inputs.LOCAL/'pilot_request_plan.json', OUT/'model_catalog_check.json'):
        sources[str(path)] = sha(path)
    plan = dict(stage='capability', original_pilot_cell=original['cell_id'], endpoint=endpoint,
                sources=sources, cells=[probe_cell(original, m) for m in MODELS],
                budget_cny=30, reservation_cny_per_attempt=1,
                price_status='not_yet_verified; usage is saved, no actual zero-charge inference',
                prompt_and_image_rule='exact vsi_v2 pilot prompt, image order and SHA256; no reference reads',
                enable_thinking='omitted for classic qwen-vl-max',
                selection_rule='newest documented snapshot first; alias only after explicit unavailable-model result')
    immutable(PRIVATE/'plan.json', plan)
    public = dict(plan, cells=[{k:v for k,v in c.items() if k != 'prompt'} for c in plan['cells']],
                  private_plan_sha256=sha(PRIVATE/'plan.json'))
    immutable(OUT/'MODEL_CHECK_PLAN.json', public)
    immutable(OUT/'MODEL_CHECK_PLAN.sha256.json', dict(sha256=sha(OUT/'MODEL_CHECK_PLAN.json')))


def load_plan():
    if sha(OUT/'MODEL_CHECK_PLAN.json') != read(OUT/'MODEL_CHECK_PLAN.sha256.json')['sha256']:
        raise ValueError('Model check public plan changed')
    public = read(OUT/'MODEL_CHECK_PLAN.json')
    if sha(PRIVATE/'plan.json') != public['private_plan_sha256']:
        raise ValueError('Model check private plan changed')
    plan = read(PRIVATE/'plan.json')
    guard = old_runtime.FrozenGuard(plan['sources'])
    guard.verify()
    for cell in plan['cells']:
        guard.verify(zip(cell['images'], cell['image_sha256'], strict=True))
        if engine.canonical_sha({k:v for k,v in cell.items() if k!='cell_sha256'}) != cell['cell_sha256']:
            raise ValueError('Probe cell changed')
    return plan, guard


class Client(engine.Client):
    def __init__(self, endpoint, key, guard):
        super().__init__(endpoint, key)
        self.guard = guard

    def admit(self, cell, number, request_file):
        self.guard.verify(zip(cell['images'], cell['image_sha256'], strict=True))
        return super().admit(cell, number, request_file)

    def settle(self, cell, number, record):
        if record.get('http_status') in (401, 403):
            self.halt('api_access_denied')
        if record.get('finish_reason') == 'length':
            self.halt('capability_check_truncated')
        super().settle(cell, number, record)


def export():
    for folder in ('attempt_starts', 'attempts'):
        for path in (PRIVATE/folder).glob('*.json'):
            immutable(OUT/'model_check'/folder/path.name, read(path))
    for path in (PRIVATE/'responses').glob('*.json'):
        row = {k:v for k,v in read(path).items() if k != 'prompt'}
        row['private_response_sha256'] = sha(path)
        immutable(OUT/'model_check/responses'/path.name, row)
    ledger = PRIVATE/'budget_ledger.json'
    if ledger.exists():
        value = dict(read(ledger), price_status='not_yet_verified',
                     note='Known settled CNY is unconfirmed, not proof of zero charges; full CNY1/attempt reserved.')
        (OUT/'budget_ledger.json').write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def run(model):
    with engine.runner_lock():
        plan, guard = load_plan()
        endpoint, key = old_runtime.config()
        if endpoint != plan['endpoint']:
            raise ValueError('Endpoint changed')
        cell = next(c for c in plan['cells'] if c['generation']['model'] == model)
        client = Client(endpoint, key, guard)
        try:
            status = client.request(cell)
        finally:
            export()
        path = PRIVATE/'responses'/f'{cell["cell_id"]}.json'
        final = read(path) if path.exists() else {}
        attempt = read(final['raw_response_file']) if final else {}
        body = attempt.get('response_json') or {}
        summary = dict(model_requested=model, status=status, http_status=attempt.get('http_status'),
                       error=body.get('error'), returned_model=body.get('model'), usage=attempt.get('usage'),
                       finish_reason=attempt.get('finish_reason'), stop_reason=client.reason,
                       images_sent=len(cell['images']), budget=client.budget_snapshot())
        immutable(OUT/'model_check'/f'{model}_summary.json', summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'validate', 'run'))
    parser.add_argument('--model', choices=MODELS)
    args = parser.parse_args()
    if args.action == 'freeze':
        freeze(); print('Frozen capability plan: 2 candidate models, same 32-image pilot cell; no requests sent.')
    elif args.action == 'validate':
        load_plan(); print('Source, prompt and image SHA256 checks passed; no requests sent.')
    elif args.model:
        run(args.model)
    else:
        parser.error('--model is required for run')
