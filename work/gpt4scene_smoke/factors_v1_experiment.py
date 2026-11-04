"""Freeze and run factors_v1 inputs without loading reference answers."""
import argparse
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import threading

import baseline_v1 as baseline
import factors_v1 as factors
import factors_v1_prepare as prepare

ROOT, OUT, BASE = prepare.ROOT, prepare.OUT, prepare.BASE
BASE_FINAL = BASE / 'resume_20261102_01/final'
PREREG = OUT / 'PREREGISTRATION.md'
REGISTERED = (PREREG, *(ROOT / n for n in ('factors_v1.py', 'marker_removal.py', 'test_factors_v1.py')))
SOURCES = (*REGISTERED, *(ROOT / n for n in ('factors_v1_prepare.py', 'factors_v1_experiment.py',
                                          'test_factors_v1_experiment.py', 'analysis_v2_experiment.py',
                                          'baseline_v1.py', 'run.py')))
_spec = importlib.util.spec_from_file_location('_factors_request_engine', ROOT / 'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(engine)
engine.OUT = OUT
engine.PHASES = ('test',)
read, sha = engine.read, engine.sha
EXPECTED_COUNTS = (9, 5, 8, 4, 32, 8, 4)


def cells_for(old, p_images, mapping, image_hashes):
    suffix = baseline.prompt({'prompt': ''}, 'P')
    if not old['prompt'].endswith(suffix) or old['images'] != p_images or old['generation'] != engine.GEN:
        raise ValueError('Frozen P prompt, images or generation differs')
    question = old['prompt'][:-len(suffix)]
    prompt = baseline.prompt({'prompt': question}, 'P')
    for condition, count in zip(factors.NEW, EXPECTED_COUNTS, strict=True):
        images = factors.images_for(p_images, condition, mapping)
        if len(images) != count or (condition.startswith('U_') and not set(images) <= set(mapping.values())):
            raise ValueError(f'Unexpected image list for {condition}')
        upper = 250 * count + len(prompt.encode('utf-8')) + 128
        cell = dict(cell_id=f"test_{condition}_{old['scene_id']}_{old['qid']}", phase='test', stage='test',
                    config=condition, scene_id=old['scene_id'], qid=old['qid'], question=question,
                    prompt=prompt, images=images, image_sha256=[image_hashes[path] for path in images],
                    generation=dict(engine.GEN), reserved_cost_microcny=upper + 10 * engine.GEN['max_tokens'])
        cell['cell_sha256'] = engine.canonical_sha(cell)
        yield cell


def plan_path():
    return OUT / 'test_request_plan.json'


def freeze():
    qa_file = OUT / 'marker_qa.json'
    qa = read(qa_file)
    rows = qa['frames']
    scenes = prepare.input_manifest()
    jobs = list(prepare.frame_jobs(scenes))
    if len(rows) != 1504 or not prepare.summarize(rows)['passed'] or len(rows) != len(jobs):
        raise ValueError('Marker QA has not passed the registered threshold')
    if qa['input_manifest_sha256'] != sha(prepare.INPUTS) or qa['contact_sheet_sha256'] != sha(OUT / 'qa_contact_sheet.jpg'):
        raise ValueError('QA input or contact sheet changed')
    source_hashes = {str(path): sha(path) for path in (*SOURCES, prepare.INPUTS, prepare.ARCHIVED_INPUTS,
                     BASE / 'frozen_hashes.json', BASE_FINAL / 'request_plan.json', qa_file,
                     OUT / 'marker_qa.md', OUT / 'qa_contact_sheet.jpg')}
    image_hashes = {}
    mapping = {}
    for row, (scene, index, marked, src, dst) in zip(rows, jobs, strict=True):
        identity = (row['scene_id'], row['frame_index'], row['marked'], row['original'], row['unmarked'])
        if identity != (scene, index, marked, str(src), str(dst)) or sha(dst) != row['unmarked_sha256']:
            raise ValueError(f'QA frame differs from the registered input: {dst}')
        mapping[marked] = str(dst)
        image_hashes[str(dst)] = row['unmarked_sha256']
    frozen = read(BASE / 'frozen_hashes.json')
    for entry in scenes.values():
        for path in entry['P']:
            expected = frozen[Path(path).relative_to(BASE).as_posix()]
            if sha(path) != expected:
                raise ValueError(f'Frozen P image changed: {path}')
            image_hashes[path] = expected
    original = read(BASE_FINAL / 'request_plan.json')
    old = [cell for cell in original['cells'] if cell['config'] == 'P']
    if len(old) != 500 or len({(c['scene_id'], str(c['qid'])) for c in old}) != 500 or {c['scene_id'] for c in old} != set(scenes):
        raise ValueError('Unexpected frozen test case set')
    cells = [cell for case in old for cell in cells_for(case, scenes[case['scene_id']]['P'], mapping, image_hashes)]
    random.Random(0).shuffle(cells)
    estimate = sum(c['reserved_cost_microcny'] for c in cells) / 1e6
    plan = dict(phase='test', seed=0, endpoint=original['endpoint'], prereg_sha256=sha(PREREG),
                sources=source_hashes, images=image_hashes, cells=cells,
                first_attempt_reserve_cny=estimate, budget_cny=30,
                accounting='250 input tokens per image plus prompt UTF-8 byte count and 128 framing; 256 output tokens')
    engine.write(plan_path(), plan)
    engine.write(plan_path().with_suffix('.sha256.json'), {'sha256': sha(plan_path())})
    return dict(cells=len(cells), frozen_images=len(image_hashes), first_attempt_reserve_cny=estimate)


def load_plans(phase='all', allow_missing=False):
    path = plan_path()
    if not path.exists() and allow_missing:
        return []
    if phase not in ('all', 'test') or sha(path) != read(path.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Frozen factors request plan changed')
    return [read(path)]


def validate(phase='test'):
    plan, = load_plans(phase)
    for path, digest in {**plan['sources'], **plan['images']}.items():
        if sha(path) != digest:
            raise ValueError(f'Frozen factors input changed: {path}')
    return plan


class Client(engine.Client):
    def __init__(self, endpoint, key):
        super().__init__(endpoint, key)
        self.plan, = load_plans()
        self.plan_hash = sha(plan_path())
        self.slots = threading.Condition()
        self.active = 0
        self.streak = 0
        self.limit = 2 if (OUT / 'rate_limit.json').exists() else 4

    def halt(self, reason):
        super().halt(reason)
        with self.slots:
            self.slots.notify_all()

    def admit(self, cell, number, request_file):
        with self.slots:
            self.slots.wait_for(lambda: self.stop.is_set() or self.active < self.limit)
            if self.stop.is_set():
                return None
            self.active += 1
        record = None
        try:
            if sha(plan_path()) != self.plan_hash or sha(plan_path().with_suffix('.sha256.json')) != self.sidecar_hash:
                raise ValueError('Frozen factors request plan changed during execution')
            for path, digest in (*self.plan['sources'].items(), *zip(cell['images'], cell['image_sha256'], strict=True)):
                if sha(path) != digest:
                    raise ValueError(f'Frozen factors input changed: {path}')
            record = super().admit(cell, number, request_file)
            return record
        finally:
            if record is None:
                self.release_slot()

    def release_slot(self):
        with self.slots:
            self.active -= 1
            self.slots.notify_all()

    def settle(self, cell, number, record):
        try:
            with self.slots:
                status = record.get('http_status')
                code = str(record.get('error_code') or '').lower()
                limited = status == 429 or any(term in code for term in ('throttl', 'ratelimit', 'rate_limit', 'toomanyrequests'))
                self.streak = self.streak + 1 if limited else 0
                if self.limit == 4 and (status == 429 or self.streak >= 2):
                    self.limit = 2
                    event = dict(cell_id=cell['cell_id'], http_status=status, workers=2, at=engine.now())
                    engine.write(OUT / 'rate_limit.json', event)
                    print(json.dumps(event), flush=True)
            super().settle(cell, number, record)
            usage = record.get('usage') or {}
            if usage.get('prompt_tokens', 0) + 10 * usage.get('completion_tokens', 0) > cell['reserved_cost_microcny']:
                self.halt('observed_usage_exceeds_cell_reservation')
        finally:
            self.release_slot()


engine.load_plans = load_plans
engine.validate = validate
engine.Client = Client


def run(env_file):
    Client.sidecar_hash = sha(plan_path().with_suffix('.sha256.json'))
    return engine.run('test', 3500, 4, env_file)


def require_registered_main():
    branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip()
    if branch != 'main':
        raise RuntimeError('Run requires main')
    for path in REGISTERED:
        committed = subprocess.check_output(['git', 'show', f'HEAD:./{path.relative_to(ROOT)}'], cwd=ROOT)
        if committed != path.read_bytes():
            raise RuntimeError(f'Registered source differs from main: {path.name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'validate', 'status', 'run'))
    parser.add_argument('--qa-reviewed', action='store_true')
    args = parser.parse_args()
    if args.action == 'run':
        if not args.qa_reviewed:
            parser.error('Explicit user confirmation of the QA is required before run')
        plan = validate()
        if plan['first_attempt_reserve_cny'] > 30:
            raise RuntimeError('Frozen cost estimate exceeds ¥30')
        require_registered_main()
        result = run(ROOT / '.env.mainland')
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        return 2 if result.get('stop_reason') else 0
    if args.action == 'validate':
        result = {'valid': True, 'cells': len(validate()['cells'])}
    elif args.action == 'freeze':
        result = freeze()
    else:
        result = engine.status()
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
