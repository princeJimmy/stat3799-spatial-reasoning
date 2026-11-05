"""Freeze answer-free S5/Q5 requests from the reviewed sparse render manifests."""
import argparse
import hashlib
import json
from pathlib import Path

import baseline_v1
import sparse_v1_runtime as runtime


ROOT, OUT = runtime.ROOT, runtime.OUT
CONDITIONS = ('S5_4', 'Q5_4')
RENDER_FILES = {'pilot': 'dev_render_manifest.json', 'test': 'render_manifest.json'}


def plan_path(model, stage):
    if model not in runtime.MODEL_CONFIG or stage not in RENDER_FILES:
        raise ValueError('Unknown sparse model or stage')
    return OUT / f'{model}_{stage}_plan.json'


def sidecar(path):
    return path.with_suffix('.sha256.json')


def identity(row):
    return row['scene_id'], str(row['qid'])


def cases_from_render(render, historical, expected):
    """Compare whitelisted identity/input fields without accessing answer fields."""
    cases = render['questions']
    if len(cases) != expected or len({identity(row) for row in cases}) != expected:
        raise ValueError('Unexpected number of sparse questions')
    old = {identity(row): row for row in historical}
    if len(old) != expected or set(old) != {identity(row) for row in cases}:
        raise ValueError('Sparse questions differ from the frozen question set')
    for case in cases:
        previous = old[identity(case)]
        prompt = baseline_v1.prompt({'prompt': case['question']}, 'P')
        if prompt != case['prompt'] or prompt != previous['prompt']:
            raise ValueError('Sparse prompt differs from the unchanged P prompt')
        if case['M_N_4']['images'] != previous['images']:
            raise ValueError('Sparse rendering did not use the frozen four input frames')
        if case['question_sha256'] != hashlib.sha256(case['question'].encode()).hexdigest():
            raise ValueError('Question hash differs from rendered question')
        for condition in CONDITIONS:
            if len(case[condition]['images']) != 4 or len(case[condition]['retained_counts']) != 4:
                raise ValueError('Sparse condition requires exactly four frames')
            if any('3D_with_text' in Path(p).name for p in case[condition]['images']):
                raise ValueError('Sparse condition cannot contain BEV')
            if len(case[condition]['selected_ids']) > 5:
                raise ValueError('Sparse condition selected more than five IDs')
    return sorted(cases, key=identity)


def make_cells(model, stage, cases, images):
    generation = runtime.MODEL_CONFIG[model]['generation']
    cells = []
    for case in cases:
        for condition in CONDITIONS:
            paths = list(case[condition]['images'])
            cell = dict(cell_id=f"{stage}_{model}_{condition}_{case['scene_id']}_{case['qid']}",
                        model=model, stage=stage, config=condition,
                        scene_id=case['scene_id'], qid=case['qid'], prompt=case['prompt'],
                        images=paths, image_sha256=[images[p] for p in paths], generation=dict(generation))
            cell['cell_sha256'] = runtime.canonical_sha(cell)
            cells.append(cell)
    return cells


def original_cases(stage):
    if stage == 'pilot':
        source = ROOT / 'results/gpt4o_v1/pilot_request_plan.json'
        records = runtime.read(source)['cells']
        conditions = [r for r in records if r['config'] == 'M_N_4']
    else:
        source = ROOT / 'results/factors_v1/test_request_plan.json'
        records = runtime.read(source)['cells']
        conditions = [r for r in records if r['config'] == 'M_N_4']
    digest_file = sidecar(source)
    if runtime.sha(source) != runtime.read(digest_file)['sha256']:
        raise ValueError('Historical answer-free request plan checksum mismatch')
    # Request plans are answer-free. Never load eval_set, ScanQA annotations or response files here.
    return conditions, source, digest_file


def verify_sources(sources):
    for name, expected in sources.items():
        if runtime.sha(name) != expected:
            raise ValueError(f'Frozen render source changed: {name}')


def prepare(model, stage):
    destination = plan_path(model, stage)
    if destination.exists():
        return load_plan(model, stage)
    render_path = OUT / RENDER_FILES[stage]
    render = runtime.read(render_path)
    verify_sources(render['sources'])
    historical, historical_path, digest_file = original_cases(stage)
    expected = 5 if stage == 'pilot' else 500
    cases = cases_from_render(render, historical, expected)
    wanted = {p for case in cases for condition in CONDITIONS for p in case[condition]['images']}
    images = {p: render['images'][p] for p in sorted(wanted)}
    verify_sources(images)
    prereg = OUT / 'PREREGISTRATION.md'
    prereg_digest = OUT / 'PREREGISTRATION.sha256'
    if runtime.sha(prereg) != prereg_digest.read_text().split()[0]:
        raise ValueError('Preregistration checksum mismatch')
    code = sorted(ROOT.glob('sparse_v1*.py')) + sorted(ROOT.glob('test_sparse_v1*.py'))
    source_paths = [*code, ROOT / 'baseline_v1.py', ROOT / 'run.py', ROOT / 'marker_removal.py',
                    ROOT / 'spatial_scoring.py', ROOT / 'gpt4o_v1_runner.py',
                    prereg, prereg_digest, render_path, historical_path, digest_file,
                    OUT / 'ocr_qa.json', OUT / 'ocr_qa.md', OUT / 'render_qa.md',
                    OUT / 'template_labels.json', OUT / 'mask3d_predictions.json']
    sources = dict(render['sources'])
    sources.update({str(p.resolve()): runtime.sha(p) for p in source_paths})
    plan = dict(schema='sparse_v1_request_plan_v1', model=model, stage=stage, seed=0,
                render_manifest=str(render_path), sources=sources, images=images,
                question_count=expected, conditions=list(CONDITIONS),
                cells=make_cells(model, stage, cases, images), reference_answers_read=False)
    runtime.publish(destination, plan)
    runtime.publish(sidecar(destination), {'sha256': runtime.sha(destination)})
    return load_plan(model, stage)


def load_plan(model, stage):
    return runtime.load_plan(plan_path(model, stage), model, stage)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', choices=tuple(runtime.MODEL_CONFIG))
    parser.add_argument('stage', choices=tuple(RENDER_FILES))
    args = parser.parse_args()
    plan = prepare(args.model, args.stage)
    print(json.dumps(dict(plan=str(plan_path(args.model, args.stage)), cells=len(plan['cells']),
                         image_files=len(plan['images']), sha256=runtime.sha(plan_path(args.model, args.stage)))))
