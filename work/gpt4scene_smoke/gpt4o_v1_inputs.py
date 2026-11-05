"""Build answer-free GPT-4o plans from the registered Qwen input files."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import random
import tempfile

from PIL import Image

import baseline_v1 as baseline
import factors_v1 as factors
import factors_v1_experiment as qwen
import factors_v1_prepare as qwen_inputs


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_v1'
DEV = ROOT / 'results/improve_v1'
GENERATION = dict(model='gpt-4o-2024-08-06', temperature=0, top_p=1, max_tokens=256, seed=0)
STAGES = {
    'pilot': ('M_N_4', 'U_N_4', 'M_N_8', 'U_N_8'),
    '4': ('M_N_4', 'U_N_4'),
    '8': ('M_N_8', 'U_N_8'),
    'bev': ('M_B_4',),
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha(value):
    text = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def plan_path(stage):
    if stage not in STAGES:
        raise ValueError(f'Unknown GPT-4o stage: {stage}')
    return OUT / f'{stage}_request_plan.json'


def sidecar(path):
    return path.with_suffix('.sha256.json')


def identity(row):
    return row['scene_id'], str(row['qid'])


def ordered_cases(cases):
    return sorted(cases, key=lambda row: (row['scene_id'], int(row['qid'])))


def prompt_for(case):
    suffix = baseline.prompt({'prompt': ''}, 'P')
    if not case['prompt'].endswith(suffix):
        raise ValueError(f'Unexpected frozen P prompt for {identity(case)}')
    original = case['prompt'][:-len(suffix)]
    return baseline.prompt({'prompt': original}, 'P')


def make_cell(stage, condition, case, p_images, unmarked, digests):
    if case['images'] != p_images:
        raise ValueError(f'Frozen P image order differs for {identity(case)}')
    paths = factors.images_for(p_images, condition, unmarked)
    markers, bev, frames = factors.CONDITIONS[condition]
    if len(paths) != frames + int(bev) or (not markers and any(p not in unmarked.values() for p in paths)):
        raise ValueError(f'Unexpected registered inputs for {condition}')
    scene, qid = case['scene_id'], case['qid']
    cell = dict(cell_id=f'{stage}_{condition}_{scene}_{qid}', stage=stage,
                config=condition, scene_id=scene, qid=qid, prompt=prompt_for(case),
                images=paths, image_sha256=[digests[path] for path in paths], generation=dict(GENERATION))
    cell['cell_sha256'] = canonical_sha(cell)
    return cell


def pilot_cases(request_plan):
    cases = [row for row in request_plan['cells'] if row['config'] == 'P0']
    scenes = sorted({row['scene_id'] for row in cases})
    if len(cases) != 200 or len({identity(row) for row in cases}) != len(cases) or len(scenes) < 5:
        raise ValueError('Unexpected frozen improve_v1 development split')
    rng = random.Random(0)
    return [rng.choice(ordered_cases(row for row in cases if row['scene_id'] == scene))
            for scene in rng.sample(scenes, 5)]


def original_matches_marked(source, marked):
    """Check that this full-resolution source reproduces its frozen P frame."""
    with Image.open(source) as image:
        image = image.convert('RGB')
        scale = min(1, 512 / max(image.size))
        resized = image.resize((int(image.width * scale), int(image.height * scale)), Image.Resampling.NEAREST)
        memory = io.BytesIO()
        resized.save(memory, format='JPEG', quality=95)
        if memory.getvalue() != Path(marked).read_bytes():
            raise ValueError(f'Development original does not reproduce frozen P: {source}')


def prepare_unmarked(source, marked, destination):
    receipt = destination.with_suffix('.json')
    provenance = dict(original=str(source), original_sha256=sha(source),
                      marked=str(marked), marked_sha256=sha(marked), unmarked=str(destination))
    if destination.exists() or receipt.exists():
        old = read(receipt)
        if any(old.get(k) != v for k, v in provenance.items()) or old.get('unmarked_sha256') != sha(destination):
            raise ValueError(f'Development unmarked image or source changed: {destination}')
        return receipt, old['unmarked_sha256']
    original_matches_marked(source, marked)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix='.jpg', dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        report = factors.make_unmarked_p_image(source, temporary)
        digest = sha(temporary)
        os.link(temporary, destination)
        write_new(receipt, {**provenance, 'unmarked_sha256': digest, 'marker_removal': report})
    finally:
        temporary.unlink(missing_ok=True)
    return receipt, digest


def development_material():
    request = DEV / 'dev_request_plan.json'
    checksum = request.with_suffix('.sha256')
    manifest = DEV / 'input_manifest.json'
    frozen = DEV / 'frozen_hashes.json'
    if sha(request) != checksum.read_text().split()[0]:
        raise ValueError('Development request-plan checksum mismatch')
    cases = pilot_cases(read(request))
    scene_data = read(manifest)
    dev_hashes = read(frozen)
    if sha(manifest) != dev_hashes['input_manifest.json']:
        raise ValueError('Development image manifest checksum mismatch')
    sources = [request, checksum, manifest, frozen]
    unmarked, images = {}, {}
    for case in cases:
        scene = case['scene_id']
        entry = scene_data[scene]
        p_images = entry['P']
        originals = entry['P_original_images']
        if case['images'] != p_images or len(originals) != len(p_images):
            raise ValueError(f'Development P inputs disagree for {scene}')
        used = {p for n in (4, 8) for p in factors.images_for(p_images, f'M_N_{n}')}
        for marked, original in zip(p_images, originals, strict=True):
            if marked not in used:
                continue
            expected = dev_hashes[Path(marked).relative_to(DEV).as_posix()]
            if sha(marked) != expected:
                raise ValueError(f'Frozen development P image changed: {marked}')
            rel = Path(original)
            if rel.parent.name != scene or not Path(marked).name.endswith('_' + rel.name):
                raise ValueError(f'Development original path mismatch: {original}')
            source = (DEV / 'assets' / rel).resolve()
            if not source.is_relative_to((DEV / 'assets').resolve()):
                raise ValueError(f'Development original escapes assets: {original}')
            dest = OUT / 'dev_unmarked' / scene / rel.name
            receipt, digest = prepare_unmarked(source, marked, dest)
            images[marked], images[str(dest)] = expected, digest
            unmarked[marked] = str(dest)
            sources.extend([source, receipt])
    return cases, scene_data, unmarked, images, sources


def test_material():
    plan = qwen.validate()
    request = qwen.BASE_FINAL / 'request_plan.json'
    cases = ordered_cases(row for row in read(request)['cells'] if row['config'] == 'P')
    if len(cases) != 500 or len({identity(row) for row in cases}) != 500:
        raise ValueError('Unexpected frozen baseline_v1 test set')
    scene_data = qwen_inputs.input_manifest()
    qa = qwen.OUT / 'marker_qa.json'
    entries = read(qa)['frames']
    unmarked = {row['marked']: row['unmarked'] for row in entries}
    if len(unmarked) != 1504 or any(not Path(value).is_relative_to(qwen.OUT / 'unmarked') for value in unmarked.values()):
        raise ValueError('Invalid frozen factors_v1 unmarked mapping')
    sources = [qwen.plan_path(), sidecar(qwen.plan_path()), request, qwen_inputs.INPUTS, qwen_inputs.ARCHIVED_INPUTS, qa]
    return cases, scene_data, unmarked, plan['images'], sources, plan['cells']


def verify_test_match(cells, old_cells):
    index = {(row['config'], *identity(row)): row for row in old_cells}
    if len(index) != len(old_cells):
        raise ValueError('Duplicate factors_v1 request identities')
    for cell in cells:
        old = index[(cell['config'], *identity(cell))]
        if any(cell[field] != old[field] for field in ('prompt', 'images', 'image_sha256')):
            raise ValueError(f'GPT-4o inputs do not match factors_v1: {cell["cell_id"]}')


def prepare(stage):
    path = plan_path(stage)
    if path.exists():
        return load_plan(stage)
    prereg = OUT / 'PREREGISTRATION.md'
    if not prereg.is_file():
        raise FileNotFoundError(prereg)
    if stage == 'pilot':
        cases, scenes, mapping, digests, sources = development_material()
        old = None
    else:
        cases, scenes, mapping, digests, sources, old = test_material()
    cells = [make_cell(stage, condition, case, scenes[case['scene_id']]['P'], mapping, digests)
             for case in cases for condition in STAGES[stage]]
    if old is not None:
        verify_test_match(cells, old)
    source_paths = {*sources, prereg, Path(__file__).resolve(), ROOT / 'factors_v1.py', ROOT / 'marker_removal.py',
                    ROOT / 'run.py', ROOT / 'baseline_v1.py'}
    plan = dict(stage=stage, seed=0, cells=cells, sources={str(p): sha(p) for p in sorted(source_paths)},
                images={p: digests[p] for p in sorted({p for row in cells for p in row['images']})})
    write_new(path, plan)
    write_new(sidecar(path), {'sha256': sha(path)})
    return load_plan(stage)


def load_plan(stage):
    path = plan_path(stage)
    if sha(path) != read(sidecar(path))['sha256']:
        raise ValueError(f'Frozen GPT-4o {stage} plan checksum mismatch')
    plan = read(path)
    conditions = STAGES[stage]
    count = 5 if stage == 'pilot' else 500
    cells = plan['cells']
    if plan['stage'] != stage or len(cells) != count * len(conditions):
        raise ValueError(f'Unexpected GPT-4o {stage} stage shape')
    for name, digest in {**plan['sources'], **plan['images']}.items():
        if sha(name) != digest:
            raise ValueError(f'Frozen GPT-4o input changed: {name}')
    ids = set()
    for i in range(0, len(cells), len(conditions)):
        group = cells[i:i + len(conditions)]
        if tuple(c['config'] for c in group) != conditions or len({identity(c) for c in group}) != 1:
            raise ValueError('Stage must contain adjacent, question-matched conditions')
        ids.add(identity(group[0]))
        for cell in group:
            body = {k: v for k, v in cell.items() if k != 'cell_sha256'}
            if (cell['stage'] != stage or cell['generation'] != GENERATION or
                    cell['cell_sha256'] != canonical_sha(body) or
                    cell['image_sha256'] != [plan['images'][p] for p in cell['images']]):
                raise ValueError(f'Frozen cell mismatch: {cell["cell_id"]}')
    if len(ids) != count:
        raise ValueError('Duplicate question in GPT-4o plan')
    return plan


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=STAGES)
    args = parser.parse_args()
    plan = prepare(args.stage)
    print(json.dumps(dict(stage=args.stage, cells=len(plan['cells']), image_files=len(plan['images']),
                          plan_sha256=sha(plan_path(args.stage)))))
