"""Prepare chronologically ordered VSI images and answer-free frozen requests."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import random

import cv2
from PIL import Image
import factors_v1
import factors_v1_prepare
import marker_removal
import vsi_v1_feasibility as f
import vsi_v1_scoring as scoring

ROOT, OUT, LOCAL = f.ROOT, f.OUT, f.LOCAL
GEN = dict(model='qwen3-vl-plus', temperature=0, top_p=1, enable_thinking=False, max_tokens=256)
CONDITIONS = ('M_B_32', 'M_N_32', 'U_N_32', 'M_B_8', 'M_N_8', 'U_N_8', 'M_B_4', 'M_N_4', 'U_N_4', 'T_0')
EXPECTED_IMAGES = (33, 32, 32, 9, 8, 8, 5, 4, 4, 0)
read, sha, save = f.read, f.sha, f.save


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def prompt(row):
    text = row['question']
    if scoring.is_mc(row['question_type']):
        if not isinstance(row['options'], list) or not 2 <= len(row['options']) <= 4:
            raise ValueError('Multiple-choice question has invalid options')
        text += '\nOptions:\n' + '\n'.join(row['options'])
        text += "\nAnswer with the option's letter from the given choices directly."
    else:
        text += '\nPlease answer the question using a single word or phrase.'
    return text + '\nDo not answer using an object ID.'


def select_cases(data):
    rng = random.Random(0)
    data = sorted(data, key=lambda r: r['id'])
    if len(data) > 700:
        groups = defaultdict(list)
        for row in data:
            groups[f.task_group(row['question_type'])].append(row)
        target = {k: 700 * len(v) / len(data) for k, v in groups.items()}
        n = {k: math.floor(x) for k, x in target.items()}
        for key in sorted(n, key=lambda k: (-(target[k] - n[k]), k))[:700-sum(n.values())]:
            n[key] += 1
        data = sorted([r for k in sorted(groups) for r in rng.sample(groups[k], n[k])], key=lambda r: r['id'])
    groups = defaultdict(list)
    for row in data:
        groups[row['question_type']].append(row)
    if len(groups) > 10:
        raise ValueError('More than ten raw VSI task labels')
    pilot = [rng.choice(groups[k]) for k in sorted(groups)]
    chosen = {r['id'] for r in pilot}
    pilot += rng.sample([r for r in data if r['id'] not in chosen], 10-len(pilot))
    ids = {r['id'] for r in pilot}
    return sorted(pilot, key=lambda r: (r['scene_name'], r['id'])), sorted(
        [r for r in data if r['id'] not in ids], key=lambda r: (r['scene_name'], r['id']))


def select():
    coverage = read(OUT / 'coverage.json')
    if not coverage['gate']['passed']:
        raise ValueError('Feasibility gate failed')
    eligible = {r['id'] for r in coverage['eligible']}
    data = [r for r in f.rows(include_questions=True) if r['id'] in eligible]
    pilot, test = select_cases(data)
    for row in pilot + test:
        if 'ground_truth' in row:
            raise ValueError('Reference found in answer-free input')
        prompt(row)
    private = dict(pilot=pilot, test=test)
    save(LOCAL / 'questions.json', private)
    public = dict(seed=0, eligible=len(data), total_selected=len(pilot)+len(test),
        sampling='Use all <=700, otherwise proportional largest-remainder allocation by eight task groups; random.Random(0).',
        pilot_selection='One seeded random question per raw task label (ten labels); top up to ten if fewer labels.',
        source_parquet_sha256=sha(f.PARQUET), answer_free_questions_sha256=sha(LOCAL / 'questions.json'),
        splits={stage: [dict(id=r['id'], scene_id=r['scene_name'], question_type=r['question_type'],
                    task=f.task_group(r['question_type']), prompt_sha256=hashlib.sha256(prompt(r).encode()).hexdigest())
                       for r in rows] for stage, rows in private.items()})
    save(OUT / 'selection.json', public)
    return private


def images_for(entry, condition):
    return [] if condition == 'T_0' else factors_v1.images_for(entry['P'], condition, entry['unmarked'])


def prepare_images():
    selected = select()
    scenes = sorted({r['scene_name'] for rows in selected.values() for r in rows})
    inventory = read(OUT / 'asset_manifest.json')
    scene_lookup = {r['scene_id']: r for r in inventory['scenes']}
    assets = {r['path']: r for r in inventory['images'] if 'sha256' in r}
    manifest = {}
    jobs = []
    for scene in scenes:
        originals = scene_lookup[scene]['required_images']
        entry = dict(P=[], unmarked={}, originals=originals)
        for index, rel in enumerate(originals):
            row = assets[rel]
            src = Path(row['local_path'])
            if sha(src) != row['sha256']:
                raise ValueError('Original image changed before resizing')
            dst = LOCAL / 'prepared' / scene / f'P_{index:02d}_{src.name}'
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                raise FileExistsError(dst)
            with Image.open(src) as image:
                image = image.convert('RGB')
                scale = min(1, 512 / max(image.size))
                image = image.resize((int(image.width*scale), int(image.height*scale)), Image.Resampling.NEAREST)
                image.save(dst, quality=95)
            entry['P'].append(str(dst))
            if index:
                unmarked = LOCAL / 'unmarked' / scene / src.name
                entry['unmarked'][str(dst)] = str(unmarked)
                jobs.append((scene, index-1, src, dst, unmarked, row['sha256']))
        manifest[scene] = entry
    cv2.setNumThreads(1)

    def remove(job):
        scene, index, src, marked, dst, original_sha = job
        if dst.exists():
            raise FileExistsError(dst)
        info = factors_v1.make_unmarked_p_image(src, dst)
        result = dict(scene_id=scene, frame_index=index, original=str(src), marked=str(marked),
                      unmarked=str(dst), original_sha256=original_sha, marked_sha256=sha(marked),
                      unmarked_sha256=sha(dst), **info)
        save(LOCAL / 'qa_rows' / scene / (src.stem + '.json'), result)
        return result
    frames = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for row in pool.map(remove, jobs):
            frames.append(row)
            if len(frames) % 100 == 0:
                print('marker removal', len(frames), '/', len(jobs), flush=True)
    summary = factors_v1_prepare.summarize(frames)
    sample = random.Random(0).sample(frames, min(40, len(frames)))
    factors_v1_prepare.contact_sheet(sample, OUT / 'qa_contact_sheet.jpg')
    report = dict(summary=summary, seed=0, version=marker_removal.VERSION,
                  frames=frames, sample=[r['original'] for r in sample],
                  contact_sheet_sha256=sha(OUT / 'qa_contact_sheet.jpg'))
    save(OUT / 'marker_qa.json', report)
    text = (f'# vsi_v1 去编号质控\n\n使用 {marker_removal.VERSION}，先对原分辨率帧调用 factors_v1.make_unmarked_p_image，'
            '再用 RGB、NEAREST、长边512、JPEG质量95生成输入。\n\n'
            f'处理 {summary["scenes"]} 场景、{summary["frames"]} 帧；单圆点去除 {summary["markers_removed"]} 个、'
            f'重叠簇去除 {summary["marker_clusters_removed"]} 个。'
            f'自动残留 {summary["frames_with_residual"]}/{summary["frames"]} 帧（{summary["residual_frame_rate"]:.2%}），'
            f'5%阈值{ "通过" if summary["passed"] else "未通过"}。\n\n'
            '种子0抽取40帧，生成 qa_contact_sheet.jpg，每对左为带编号、右为去编号。'
            '自动检测器与去编号程序共享检测方法，因此目视核对用于补充检查；真人盲核尚未进行。\n')
    with (OUT / 'marker_qa.md').open('x', encoding='utf-8') as stream:
        stream.write(text)
    images = {p: sha(p) for entry in manifest.values() for p in entry['P'] + list(entry['unmarked'].values())}
    save(OUT / 'input_manifest.json', dict(scenes=manifest, images=images, image_order='BEV first, then chronological marked/unmarked frames',
                                         image_counts=dict(zip(CONDITIONS, EXPECTED_IMAGES)), api_called=False))
    print(summary, flush=True)
    if not summary['passed']:
        raise ValueError('Marker residual rate exceeds 5%; no model calls allowed')
    return summary


def make_cell(row, stage, condition, entry, images):
    paths = images_for(entry, condition)
    message = prompt(row)
    cell = dict(cell_id=f'{stage}_{condition}_{row["scene_name"]}_{row["id"]}', stage=stage, phase=stage,
                config=condition, scene_id=row['scene_name'], qid=row['id'], question_type=row['question_type'],
                task=f.task_group(row['question_type']), prompt=message,
                prompt_sha256=hashlib.sha256(message.encode()).hexdigest(),
                images=paths, image_sha256=[images[p] for p in paths], generation=GEN,
                reserved_cost_microcny=250*len(paths)+len(message.encode())+128+256*10)
    cell['cell_sha256'] = canonical_sha(cell)
    return cell


def freeze():
    from vsi_v1_runtime import config
    endpoint, _ = config()
    qa = read(OUT / 'marker_qa.json')
    if not qa['summary']['passed']:
        raise ValueError('Marker QA failed')
    manifest = read(OUT / 'input_manifest.json')
    questions = read(LOCAL / 'questions.json')
    if sha(LOCAL / 'questions.json') != read(OUT / 'selection.json')['answer_free_questions_sha256']:
        raise ValueError('Question projection changed')
    files = list(ROOT.glob('vsi_v1*.py')) + list(ROOT.glob('test_vsi_v1*.py'))
    files += [ROOT / n for n in ('analysis_v2_experiment.py', 'factors_v1.py', 'factors_v1_prepare.py',
                                'marker_removal.py', 'run.py')]
    files += [OUT / n for n in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256', 'selection.json',
                'source_manifest.json', 'asset_manifest.json', 'coverage.json', 'input_manifest.json',
                'marker_qa.json', 'marker_qa.md', 'qa_contact_sheet.jpg', 'analysis_manifest.json')]
    files += [LOCAL / 'questions.json', LOCAL / 'official_vsibench_utils.py']
    sources = {str(p): sha(p) for p in files}
    for path, digest in manifest['images'].items():
        if sha(path) != digest:
            raise ValueError('Prepared image changed')
    for stage, rows in questions.items():
        cells = [make_cell(r, stage, c, manifest['scenes'][r['scene_name']], manifest['images'])
                 for r in rows for c in CONDITIONS]
        plan = dict(stage=stage, endpoint=endpoint, sources=sources, images=manifest['images'], cells=cells,
                    budget_cny=40, question_count=len(rows), conditions=list(CONDITIONS))
        path = LOCAL / f'{stage}_request_plan.json'
        save(path, plan)
        public = dict(plan, cells=[{k:v for k,v in c.items() if k != 'prompt'} for c in cells],
                      private_plan_sha256=sha(path), private_plan=str(path))
        save(OUT / f'{stage}_request_plan.json', public)
        save(OUT / f'{stage}_request_plan.sha256.json', {'sha256':sha(OUT / f'{stage}_request_plan.json')})


def load_plan(stage, verify_images=True):
    public_path = OUT / f'{stage}_request_plan.json'
    if sha(public_path) != read(public_path.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Public request plan changed')
    public = read(public_path)
    if sha(public['private_plan']) != public['private_plan_sha256']:
        raise ValueError('Private answer-free request plan changed')
    plan = read(public['private_plan'])
    for path, digest in plan['sources'].items():
        if sha(path) != digest:
            raise ValueError(f'Frozen source changed: {path}')
    if verify_images:
        for path, digest in plan['images'].items():
            if sha(path) != digest:
                raise ValueError(f'Frozen image changed: {path}')
    for index, cell in enumerate(plan['cells']):
        if canonical_sha({k:v for k,v in cell.items() if k != 'cell_sha256'}) != cell['cell_sha256']:
            raise ValueError('Cell checksum changed')
        if cell['config'] != CONDITIONS[index%10] or len(cell['images']) != EXPECTED_IMAGES[index%10]:
            raise ValueError('Condition order or image count changed')
        if cell['generation'] != GEN or 'ground_truth' in cell:
            raise ValueError('Generation mismatch or reference leakage')
    return plan


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'freeze'))
    args = p.parse_args()
    prepare_images() if args.action == 'prepare' else freeze()
