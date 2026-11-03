#!/usr/bin/env python3
"""Frozen objlist_v1 execution, reusing analysis_v2's request/retry/budget Client.

Inference reads only answer-free prior request plans, the registered object-list
JSON and frozen images. It never opens an annotation/split answer file or the
Mask3D source. Only ``run`` dispatches API requests. Existing files are immutable.
"""
import argparse
import collections
import hashlib
import importlib.util
import json
from pathlib import Path
import random

import baseline_v1 as baseline
import improve_v1_experiment as improve
from improve_v1_rules import classify
import objlist_v1 as objects

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/objlist_v1'
BASE = ROOT / 'results/baseline_v1'
DEV = ROOT / 'results/improve_v1'
ANALYSIS = ROOT / 'results/analysis_v2'
GEN = dict(model='qwen3-vl-plus', temperature=0, top_p=1,
           enable_thinking=False, max_tokens=256)
SUFFIX = ' Answer in a short English word or phrase. Do not answer using an object ID.'
PHASES = ('dev', 'test')
MAX_INPUT_TOKENS = 32000
NEW_CODE = ('objlist_v1_experiment.py', 'objlist_v1_analysis.py',
            'test_objlist_v1_experiment.py', 'test_objlist_v1_analysis.py')

# A private module instance isolates its output directory from all old callers.
# The original Client implementation, retries, settlement and locking are reused.
_spec = importlib.util.spec_from_file_location('_objlist_v1_client', ROOT / 'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(engine)
engine.OUT = OUT
engine.PHASES = PHASES
engine.INPUT_UPPER = MAX_INPUT_TOKENS
_engine_status = engine.status
read, sha, canonical_sha, now = engine.read, engine.sha, engine.canonical_sha, engine.now


def write(path, value, replace=False):
    engine.OUT = OUT
    return engine.write(path, value, replace=replace)


def plan_path(phase):
    if phase not in PHASES:
        raise ValueError('Unknown objlist phase')
    return OUT / f'{phase}_request_plan.json'


def stages(phase):
    return PHASES if phase == 'all' else (phase,)


def source_case(old):
    """Recover the original question from a frozen P/P0 prompt, not annotations."""
    if not old['prompt'].endswith(SUFFIX):
        raise ValueError('Original frozen P prompt suffix mismatch')
    case = dict(scene_id=old['scene_id'], qid=old['qid'], prompt=old['prompt'][:-len(SUFFIX)])
    if baseline.prompt(case, 'P') != old['prompt'] or old['generation'] != GEN:
        raise ValueError('Original P prompt/generation mismatch')
    return case


def input_upper(prompt, image_count):
    """Historical visual allowance plus conservative full-text UTF-8 byte bound.

    P historically used fewer than 6500 total input tokens; retain 8000 for
    33-image context (4000 for 16), then add the ENTIRE new text plus128 framing.
    This is an accounting bound, not an extra provider generation parameter.
    """
    if image_count not in (16, 33):
        raise ValueError('Unexpected registered image count')
    upper = (4000 if image_count == 16 else 8000) + len(prompt.encode('utf-8')) + 128
    if upper > MAX_INPUT_TOKENS:
        raise ValueError('Input bound exceeds frozen <=32K price tier')
    return upper


def make_cell(stage, variant, old, rows, image_manifest, frozen_images, source_root,
              cache=None):
    if stage not in PHASES or variant not in objects.VARIANTS:
        raise ValueError('Unknown stage or variant')
    cache = {} if cache is None else cache
    spec = objects.VARIANTS[variant]
    case = source_case(old)
    original = (improve.make_prompt(case, improve.initial_specs()['S2'])
                if spec['fewshot'] else baseline.prompt(case, 'P'))
    prompt = objects.with_list(original, rows, coords=spec['coords'])
    block = objects.format_list(rows, coords=spec['coords'])
    if prompt != block + '\n\n' + original:
        raise ValueError('Registered object-list prefix/original suffix mismatch')
    images = objects.images_for(image_manifest[spec['input']], drop_bev=spec['drop_bev'])
    expected = 16 if variant == 'L3' else 33
    if len(images) != expected:
        raise ValueError('Registered image count mismatch')
    if variant == 'L3' and (len(image_manifest['frames16']) != 17 or
                            any('3D_with_text' in Path(p).name for p in images)):
        raise ValueError('L3 must remove exactly one BEV and retain16 frames')
    if image_manifest['P'] != old['images']:
        raise ValueError('P image manifest differs from the original request')
    hashes = engine.checked_source_images(images, source_root, frozen_images, cache)
    upper = input_upper(prompt, len(images))
    cell = dict(cell_id=f"{stage}_{variant}_{case['scene_id']}_{case['qid']}",
                phase=stage, stage=stage, config=variant, scene_id=case['scene_id'],
                qid=case['qid'], question=case['prompt'], question_type=classify(case['prompt']),
                prompt=prompt, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                original_prompt_sha256=hashlib.sha256(original.encode()).hexdigest(),
                object_list_sha256=canonical_sha(rows), images=images, image_sha256=hashes,
                generation=dict(GEN), input_tokens_upper=upper,
                reserved_cost_microcny=upper + 10 * GEN['max_tokens'],
                postprocessing='S1' if variant == 'L4' else 'none',
                source_cell_id=old['cell_id'])
    cell['cell_sha256'] = canonical_sha(cell)
    return cell


def _source_material(stage):
    """Read prior request plans only; cached reference answers stay unopened."""
    source_root = DEV if stage == 'dev' else BASE
    path = source_root / ('dev_request_plan.json' if stage == 'dev' else 'request_plan.json')
    old_plan = read(path)
    wanted = 'P0' if stage == 'dev' else 'P'
    old = [c for c in old_plan['cells'] if c['config'] == wanted]
    old = sorted(old, key=lambda c: (c['scene_id'], str(c['qid'])))
    expected = 200 if stage == 'dev' else 500
    if len(old) != expected or len({(c['scene_id'], str(c['qid'])) for c in old}) != expected:
        raise ValueError('Frozen split size/identity mismatch')
    frozen_path = source_root / 'frozen_hashes.json'
    paths = [path, frozen_path, source_root / 'config_P.json']
    if any(read(source_root / 'config_P.json').get(k) != v for k, v in GEN.items()):
        raise ValueError('Frozen P generation configuration mismatch')
    if stage == 'dev':
        inputs = {}
        for scene in sorted({c['scene_id'] for c in old}):
            item = DEV / 'ablation_inputs' / f'{scene}.json'
            inputs[scene] = read(item)
            paths.append(item)
    else:
        manifest_path = BASE / 'input_manifest.json'
        frames_plan_path = ANALYSIS / 'test_request_plan.json'
        paths += [manifest_path, frames_plan_path, frames_plan_path.with_suffix('.sha256.json')]
        if sha(frames_plan_path) != read(frames_plan_path.with_suffix('.sha256.json'))['sha256']:
            raise ValueError('Original frames16 plan checksum mismatch')
        inputs = read(manifest_path)
        for c in read(frames_plan_path)['cells']:
            if c['config'] == 'frames16':
                previous = inputs[c['scene_id']].get('frames16')
                if previous is not None and previous != c['images']:
                    raise ValueError('Inconsistent frozen frames16 images')
                inputs[c['scene_id']]['frames16'] = c['images']
        if any('frames16' not in inputs[c['scene_id']] for c in old):
            raise ValueError('Missing frozen frames16 image list')
    return old, inputs, read(frozen_path), source_root, paths


def build_cells(stage, variants):
    old, inputs, frozen, source_root, paths = _source_material(stage)
    lists = read(OUT / 'object_lists.json')['lists']
    cache = {}
    cells = [make_cell(stage, variant, c, lists[c['scene_id']], inputs[c['scene_id']],
                       frozen, source_root, cache)
             for variant in variants for c in old]
    random.Random(0).shuffle(cells)
    return cells, paths


def code_paths():
    names = [*NEW_CODE, 'objlist_v1.py', 'test_objlist_v1.py', 'analysis_v2_experiment.py',
             'analysis_v2_analysis.py', 'baseline_v1.py', 'baseline_v1_score.py',
             'improve_v1_experiment.py', 'improve_v1_prepare.py', 'improve_v1_rules.py',
             'improve_v1_analysis.py', 'count_scoring_v2.py', 'run.py']
    result = [ROOT / name for name in names]
    if any(not p.is_file() for p in result):
        raise ValueError('All new execution/analysis code and tests must exist before freezing')
    return result


def analysis_source_paths():
    """Sources for later offline scoring; bytes are hashed, never JSON-parsed.

    These large resources are verified on run startup and before analysis.
    Dispatch checks their frozen manifest, avoiding repeated JAR/control scans.
    """
    import analysis_v2_analysis as metrics
    completed = BASE / 'resume_20261102_01/final'
    result = [DEV / 'dev_set.json', completed / 'eval_set.json',
              completed / 'scores_P.json', DEV / 'final_selected.json']
    for pattern, expected in [('dev_P0_*.json', 200), ('dev_S2_*.json', 200),
                              ('test_final_*.json', 500)]:
        paths = sorted((DEV / 'responses').glob(pattern))
        if len(paths) != expected:
            raise ValueError(f'Unexpected cached control file count: {pattern}')
        result.extend(paths)
    result.extend(BASE / 'deps/pycocoevalcap' / name for name in metrics.DEPENDENCY_FILES)
    result.extend(metrics.UPSTREAM / name for name in ('eval.py', 'helper.py', 'box_utils.py'))
    if any(not p.is_file() for p in result):
        raise ValueError('A frozen offline scoring source is missing')
    return result


def analysis_provenance():
    path = OUT / 'analysis_provenance.json'
    hashes = {str(p.resolve()): sha(p) for p in analysis_source_paths()}
    if path.exists():
        payload = read(path)
        if payload.get('files') != hashes:
            raise ValueError('Frozen offline scoring provenance changed')
    else:
        write(path, dict(schema_version=1, created_at=now(), files=hashes,
                         reference_access='SHA256 over bytes only; no annotation/control parsing',
                         validation='Full sources at startup and before scoring; manifest before every POST'))
    return path, hashes


def freeze(stage):
    destination = plan_path(stage)
    if destination.exists():
        raise RuntimeError('Plan already exists; validate or resume, never replace it')
    if stage == 'test':
        validate('dev')
        dev = load_plans('dev')[0]
        if any(engine.state(c) not in {'ok', 'transport_failure'} for c in dev['cells']):
            raise RuntimeError('All800 development cells must be terminal before test freeze')
        selection_file = OUT / 'dev_selection.json'
        selection = read(selection_file)
        selected = selection.get('selected')
        if selected not in objects.VARIANTS:
            raise ValueError('Selection must identify exactly one registered variant')
        variants = [selected] if selected == 'L3' else [selected, 'L3']
        selection_files = [selection_file, OUT / 'dev_log.md']
    else:
        selected, selection, selection_files = None, None, []
        variants = list(objects.VARIANTS)
    cells, sources = build_cells(stage, variants)
    paths = [*code_paths(), OUT / 'PREREGISTRATION.md', OUT / 'ID_ALIGNMENT.md',
             OUT / 'object_lists.json', DEV / 'fewshot_order.json', DEV / 'fewshot_pool.json',
             OUT / 'execution_provenance.json', BASE / 'request_plan.json',
             *sources, *selection_files]
    endpoint = read(BASE / 'request_plan.json')['endpoint']
    endpoint_host = engine.urlsplit(endpoint)
    if (endpoint_host.scheme != 'https' or endpoint_host.query or endpoint_host.username or
            not endpoint_host.hostname or not (endpoint_host.hostname == 'dashscope.aliyuncs.com'
            or endpoint_host.hostname.endswith('.cn-beijing.maas.aliyuncs.com'))):
        raise ValueError('Unexpected frozen Beijing endpoint')
    provenance_path, scoring_hashes = analysis_provenance()
    paths.append(provenance_path)
    dispatch_hashes = {str(p.resolve()): sha(p) for p in paths}
    source_hashes = {**dispatch_hashes, **scoring_hashes}
    estimate = None
    if stage == 'dev':
        # All hypothetical test conditions are used only for input-size accounting.
        # No test responses/annotations are read, and no test plan is selected here.
        hypothetical, _ = build_cells('test', list(objects.VARIANTS))
        totals = {v: sum(c['reserved_cost_microcny'] for c in hypothetical if c['config'] == v)
                  for v in objects.VARIANTS}
        dev_total = sum(c['reserved_cost_microcny'] for c in cells)
        possible = {v: (dev_total + totals[v] + (totals['L3'] if v != 'L3' else 0)) / 1e6
                    for v in objects.VARIANTS}
        estimate = dict(initial_attempt_upper_by_selection_cny=possible,
                        conservative_first_attempt_max_cny=max(possible.values()),
                        budget_cny=30, allowed=max(possible.values()) <= 30,
                        retries='Every retry reserves separately against the same rolling30CNY cap',
                        actual_bill='unknown; nominal uncached frozen1/10CNY per million')
        if not estimate['allowed']:
            write(OUT / 'pre_call_budget_stop.json', estimate)
            raise RuntimeError('Pre-call cost estimate exceeds30CNY; user approval required')
    plan = dict(schema_version=1, created_at=now(), phase=stage, seed=0, endpoint=endpoint,
                model=GEN['model'], variants=variants, selected=selected, selection=selection,
                prereg_file=str(OUT / 'PREREGISTRATION.md'),
                prereg_sha256=sha(OUT / 'PREREGISTRATION.md'), source_sha256=source_hashes,
                dispatch_source_sha256=dispatch_hashes,
                analysis_provenance_file=str(provenance_path),
                analysis_provenance_sha256=sha(provenance_path),
                request_count=len(cells), cells=cells,
                accounting=dict(budget_cny=30, scope='All new objlist_v1 dev/test attempts',
                    input_bound='8000for33images/4000for16images + entireprompt UTF8bytes +128',
                    output_tokens_upper=256, price_input_cny_per_million=1,
                    price_output_cny_per_million=10, maximum_input_price_tier=32000,
                    settlement='Reused analysis_v2.Client: known usage + unknown/inflight reserves'),
                cost_estimate=estimate, retry=dict(max_attempts=4, backoff_seconds=[1, 2, 4],
                    timeout_connect_seconds=20, timeout_read_seconds=180),
                reference_answers_loaded=False, mask3d_source_loaded=False)
    write(destination, plan)
    write(destination.with_suffix('.sha256.json'), dict(file=destination.name, sha256=sha(destination)))
    return dict(phase=stage, cells=len(cells), plan_sha256=sha(destination),
                selected=selected, cost_estimate=estimate, api_called=False)


def load_plans(phase='all', allow_missing=False):
    plans = []
    for stage in stages(phase):
        path = plan_path(stage)
        if not path.exists() and allow_missing:
            continue
        if not path.exists() or sha(path) != read(path.with_suffix('.sha256.json'))['sha256']:
            raise ValueError('Frozen request plan missing or checksum mismatch')
        plan = read(path)
        if plan['phase'] != stage or plan['seed'] != 0:
            raise ValueError('Frozen phase/seed mismatch')
        plans.append(plan)
    return plans


def validate(phase='all'):
    cache, ids = {}, set()
    for plan in load_plans(phase):
        for path, digest in plan['source_sha256'].items():
            if path not in cache:
                cache[path] = sha(path)
            if cache[path] != digest:
                raise ValueError(f'frozen_source_code_changed: {path}')
        for cell in plan['cells']:
            unsigned = {k: v for k, v in cell.items() if k != 'cell_sha256'}
            if canonical_sha(unsigned) != cell['cell_sha256'] or cell['cell_id'] in ids:
                raise ValueError('Frozen cell hash mismatch or duplicate')
            ids.add(cell['cell_id'])
            if cell['generation'] != GEN or cell['config'] not in plan['variants']:
                raise ValueError('Frozen registered generation/variant mismatch')
            if input_upper(cell['prompt'], len(cell['images'])) != cell['input_tokens_upper']:
                raise ValueError('Input reservation mismatch')
            if cell['reserved_cost_microcny'] != cell['input_tokens_upper'] + 2560:
                raise ValueError('Cost reservation mismatch')
            if len(cell['images']) != len(cell['image_sha256']):
                raise ValueError('Image/hash cardinality mismatch')
            for path, digest in zip(cell['images'], cell['image_sha256']):
                if path not in cache:
                    cache[path] = sha(path)
                if cache[path] != digest:
                    raise ValueError(f'Frozen image changed: {path}')
    return dict(valid=True, cells=len(ids), files_checked=len(cache), api_called=False)


def status(phase='all'):
    engine.OUT = OUT
    result = _engine_status(phase)
    result['by_configuration'] = {
        f"{p['phase']}_{v}": dict(planned=sum(c['config'] == v for c in p['cells']),
            counts=dict(collections.Counter(engine.state(c) for c in p['cells'] if c['config'] == v)))
        for p in load_plans(phase, allow_missing=True) for v in p['variants']}
    attempts = [read(p) for p in (OUT / 'attempts').glob('*.json')]
    result['retry_attempts'] = sum(a['attempt'] > 1 for a in attempts)
    result['tokens'] = {k: sum((a.get('usage') or {}).get(k, 0) for a in attempts)
                        for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    return result


class Client(engine.Client):
    def __init__(self, endpoint, key):
        super().__init__(endpoint, key)
        self.dispatch_sources = {}
        self.dispatch_cells = {}
        for plan in load_plans('all', allow_missing=True):
            path = plan_path(plan['phase'])
            self.dispatch_sources.update(plan.get('dispatch_source_sha256', plan['source_sha256']))
            self.dispatch_sources[str(path)] = sha(path)
            sidecar = path.with_suffix('.sha256.json')
            self.dispatch_sources[str(sidecar)] = sha(sidecar)
            for cell in plan['cells']:
                self.dispatch_cells[cell['cell_id']] = cell['cell_sha256']

    def dispatch_guard(self, cell):
        """Check actual bytes before each initial dispatch and automatic retry."""
        unsigned = {k: v for k, v in cell.items() if k != 'cell_sha256'}
        if (self.dispatch_cells.get(cell['cell_id']) != cell['cell_sha256'] or
                canonical_sha(unsigned) != cell['cell_sha256']):
            self.halt('frozen_cell_changed')
            raise RuntimeError('frozen_cell_changed')
        checks = dict(self.dispatch_sources)
        checks.update(zip(cell['images'], cell['image_sha256']))
        for path, digest in checks.items():
            try:
                unchanged = sha(path) == digest
            except OSError:
                unchanged = False
            if not unchanged:
                self.halt('frozen_source_code_changed')
                raise RuntimeError(f'frozen_source_code_changed: {path}')

    def admit(self, cell, number, request_file):
        # The inherited request method invokes admit immediately before POST,
        # including each retry; no reservation or dispatch follows a mismatch.
        self.dispatch_guard(cell)
        return super().admit(cell, number, request_file)

    def settle(self, cell, number, record):
        super().settle(cell, number, record)
        if (record.get('usage') or {}).get('prompt_tokens', 0) > cell['input_tokens_upper']:
            self.halt('observed_input_exceeds_per_cell_reserved_upper_bound')


engine.plan_path = plan_path
engine.load_plans = load_plans
engine.validate = validate
engine.status = status
engine.Client = Client


def run(phase, max_jobs, workers, env_file):
    engine.OUT = OUT
    return engine.run(phase, max_jobs, workers, env_file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('freeze', 'validate', 'status'):
        item = sub.add_parser(command)
        item.add_argument('--phase', choices=(*PHASES, 'all') if command != 'freeze' else PHASES,
                          default='dev' if command == 'freeze' else 'all')
    running = sub.add_parser('run')
    running.add_argument('--phase', choices=PHASES, required=True)
    running.add_argument('--max-jobs', type=int, default=1800)
    running.add_argument('--workers', type=int, default=4)
    running.add_argument('--env-file', type=Path, default=ROOT / '.env.mainland')
    args = parser.parse_args()
    result = (run(args.phase, args.max_jobs, args.workers, args.env_file)
              if args.command == 'run' else globals()[args.command](args.phase))
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if args.command == 'run' and result.get('stop_reason'):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
