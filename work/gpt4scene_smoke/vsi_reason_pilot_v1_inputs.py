"""Answer-free, byte-bound input preparation for the 265-question reasoning pilot."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import random
import sys

import numpy as np

import vsi_objlist_v1_inputs as lists
import vsi_v2_inputs as v2
import vsi_v3_inputs as v3

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/vsi_reason_pilot_v1'
LOCAL = OUT / 'local_data'
TASKS = ('object_abs_distance', 'object_size_estimation', 'room_size_estimation', 'object_counting')
COUNTS = dict(zip(TASKS, (83, 108, 14, 60)))
CONDITIONS = ('TH', 'THL', 'U32', 'U64')
GEN = dict(v3.GEN)
MODEL = 'qwen3.6-plus-2026-04-02'
PRICES = dict(input_cny_per_million=2, output_cny_per_million=12, input_tier_max=256000)
BUDGET = 30
read, sha, canonical_sha, save, text = lists.read, lists.sha, lists.canonical_sha, lists.save, lists.text


def check_plan():
    if sha(OUT / 'PLAN.md') != (OUT / 'PLAN.sha256').read_text().split()[0]:
        raise ValueError('Frozen PLAN changed')


def original_plans():
    """Validate exact historical plan bytes, without traversing their source trees."""
    plans = {}
    for label, path in [('v2', v2.OUT / 'test_request_plan.json'),
                        ('v3', v3.OUT / 'test_request_plan.json'),
                        ('list', lists.OUT / 'stage1_request_plan.json')]:
        pub = read(path)
        if sha(path) != read(path.with_suffix('.sha256.json'))['sha256']:
            raise ValueError('Original public plan changed: ' + label)
        if sha(pub['private_plan']) != pub['private_plan_sha256']:
            raise ValueError('Original private plan changed: ' + label)
        plans[label] = read(pub['private_plan'])
        lists.reject_references(plans[label]['cells'])
    if len({p['endpoint'] for p in plans.values()}) != 1:
        raise ValueError('Original endpoints differ')
    return plans


def choose_pilot(questions):
    rng = random.Random(0)
    groups = [rng.sample(sorted((r for r in questions if r['question_type'] == t), key=lambda x: x['id']), 5) for t in TASKS]
    pilot = [groups[t][k]['id'] for k in range(5) for t in range(4)]
    remaining = sorted(r['id'] for r in questions if r['id'] not in set(pilot))
    random.Random(0).shuffle(remaining)
    return pilot, remaining


def uniform_indices(total, count=64):
    if total < count:
        raise ValueError('Video too short for unique requested frames')
    return np.rint(np.linspace(0, total - 1, count)).astype(int).tolist()


def extract_scene(scene, video):
    import cv2
    from vsi_v2_frames import prepare_api_image, video_frame
    if sha(video['path']) != video['sha256']:
        raise ValueError('Frozen video changed: ' + scene)
    dest = LOCAL / 'frame_receipts' / (scene + '.json')
    indices = uniform_indices(video['frames'])
    if dest.exists():
        old = read(dest)
        if old['indices'] != indices or old['video_sha256'] != video['sha256']:
            raise ValueError('Existing extraction changed')
        for r in old['frames']:
            if sha(r['image']['path']) != r['image']['sha256']:
                raise ValueError('Existing U64 image changed')
        return old
    cap = cv2.VideoCapture(video['path'])
    try:
        if int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) != video['frames']:
            raise ValueError('Video frame count mismatch')
        rows = []
        for position, index in enumerate(indices):
            receipt = LOCAL / 'individual_frame_receipts' / scene / f'{position:02d}.json'
            if receipt.exists():
                row = read(receipt)
                if row['video_frame'] != index or sha(row['image']['path']) != row['image']['sha256']:
                    raise ValueError('Partial frame receipt mismatch')
            else:
                path = LOCAL / 'u64' / scene / f'{position:02d}_v{index}.jpg'
                row = dict(position=position, video_frame=index,
                           image=prepare_api_image(video_frame(cap, index, video['frames']), path))
                save(receipt, row)
            rows.append(row)
    finally:
        cap.release()
    result = dict(scene=scene, indices=indices, video_sha256=video['sha256'], video_path=video['path'], frames=rows)
    save(dest, result)
    return result


def prepare():
    check_plan()
    old_selection = read(v2.OUT / 'selection.json')
    if sha(v2.LOCAL / 'questions.json') != old_selection['answer_free_questions_sha256']:
        raise ValueError('Question projection changed')
    all_dev = read(v2.LOCAL / 'questions.json')['test']
    lists.reject_references(all_dev)
    if len(all_dev) != 570 or {r['id'] for r in all_dev} != {r['id'] for r in old_selection['splits']['test']}:
        raise ValueError('Development scope mismatch')
    questions = [r for r in all_dev if r['question_type'] in TASKS]
    from collections import Counter
    if Counter(r['question_type'] for r in questions) != COUNTS:
        raise ValueError('Expected 83/108/14/60 questions')
    pilot, remainder = choose_pilot(questions)
    order = pilot + remainder
    lookup = {r['id']: r for r in questions}
    save(LOCAL / 'questions.json', [lookup[k] for k in order])
    save(OUT / 'selection.json', dict(seed=0, allowed_development_ids=sorted(r['id'] for r in all_dev),
         pilot_ids=pilot, remaining_ids=remainder, all_ids=order, counts=COUNTS,
         rows=[{k: lookup[q][k] for k in ('id', 'scene_name', 'question_type')} for q in order],
         source_sha256=sha(v2.OUT / 'selection.json')))
    scenes = sorted({r['scene_name'] for r in questions})
    videos = read(v2.OUT / 'video_manifest.json')['videos']
    extracted = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(extract_scene, s, videos[s]): s for s in scenes}
        for future in as_completed(jobs):
            s = jobs[future]
            extracted[s] = future.result()
            print(f'U64 prepared {len(extracted)}/{len(scenes)} {s}', flush=True)
    plans = original_plans()
    lookups = {name: {(c['qid'], c['config']): c for c in p['cells']} for name, p in plans.items()}
    object_lists = read(lists.OUT / 'object_lists.json')['lists']
    images, scenes_manifest = {}, {}
    for scene in scenes:
        qid = next(r['id'] for r in questions if r['scene_name'] == scene)
        rg = lookups['v3'][qid, 'R_G32']
        ru = lookups['v2'][qid, 'R_U32']
        new = dict(R_G32=rg['images'], U32=ru['images'],
                   U64=[r['image']['path'] for r in extracted[scene]['frames']],
                   u64_indices=extracted[scene]['indices'], video_sha256=videos[scene]['sha256'])
        for c in (rg, ru):
            for p, h in zip(c['images'], c['image_sha256'], strict=True):
                if sha(p) != h:
                    raise ValueError('Historical image changed')
                images[p] = h
        for row in extracted[scene]['frames']:
            images[row['image']['path']] = row['image']['sha256']
        scenes_manifest[scene] = new
    for q in questions:
        rg = lookups['v3'][q['id'], 'R_G32']; rl = lookups['list'][q['id'], 'q36_RL']
        if rg['generation'] != GEN or rl['generation'] != GEN or GEN['model'] != MODEL:
            raise ValueError('Historical generation differs')
        if rg['prompt'] != v2.prompt(q) or rl['prompt'] != lists.block(object_lists[q['scene_name']], 'RL') + '\n\n' + rg['prompt']:
            raise ValueError('Historical prompt/list bytes differ')
        if rg['images'] != rl['images'] or rg['image_sha256'] != rl['image_sha256']:
            raise ValueError('Historical RG/list image bytes differ')
    save(OUT / 'input_manifest.json', dict(scenes=scenes_manifest, images=images,
         videos={s: videos[s] for s in scenes}, count=len(scenes), reference_values_read=False))
    from PIL import Image, ImageDraw
    contact = LOCAL / 'u64_contact_sheet.jpg'
    if not contact.exists():
        sample_scenes = random.Random(0).sample(scenes, 6)
        canvas = Image.new('RGB', (768, 2 * 212), 'white'); draw = ImageDraw.Draw(canvas)
        sample = []
        for n, s in enumerate(sample_scenes):
            row = extracted[s]['frames'][32]
            with Image.open(row['image']['path']) as im:
                canvas.paste(im.resize((256, 192)), ((n % 3) * 256, (n // 3) * 212))
            draw.text(((n % 3) * 256 + 3, (n // 3) * 212 + 194), f'{s} v{row["video_frame"]}', fill='black')
            sample.append(dict(scene=s, video_frame=row['video_frame'], image_sha256=row['image']['sha256']))
        canvas.save(contact, quality=95)
        save(OUT / 'frame_qa.json', dict(sample=sample, contact_sheet=str(contact), sha256=sha(contact),
             generated_frames=64*len(scenes), image_counts=dict(TH=32, THL=32, U32=32, U64=64)))
    return dict(questions=len(questions), scenes=len(scenes), frames=64*len(scenes))


def make_cell(q, condition, originals, manifest):
    rg, rl, ru = originals
    source = rl if condition == 'THL' else rg
    generation = dict(GEN, enable_thinking=condition in ('TH', 'THL'),
                      max_tokens=4096 if condition in ('TH', 'THL') else 256)
    if generation['enable_thinking']:
        generation.update(stream=True, stream_options={'include_usage': True})
    paths = source['images'] if condition in ('TH', 'THL') else ru['images'] if condition == 'U32' else manifest['scenes'][q['scene_name']]['U64']
    prompt = source['prompt']
    upper = 500*len(paths) + len(prompt.encode()) + 1024
    if upper > PRICES['input_tier_max']:
        raise ValueError('Input upper bound exceeds price tier')
    reserve = upper*2 + (generation['max_tokens'] + (81920 if generation['enable_thinking'] else 0))*12
    cell = dict(cell_id=f'dev_{condition}_{q["scene_name"]}_{q["id"]}', qid=q['id'],
                scene_id=q['scene_name'], question_type=q['question_type'], stage='dev', phase='dev', config=condition,
                images=list(paths), image_sha256=[manifest['images'][p] for p in paths],
                prompt=prompt, prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(), generation=generation,
                input_upper=upper, reserved_cost_microcny=reserve, source_cell_id=source['cell_id'])
    cell['cell_sha256'] = canonical_sha(cell)
    return cell


def freeze():
    check_plan()
    if not (OUT / 'FRAME_QA_REVIEW.md').exists():
        raise ValueError('Visual frame inspection receipt required')
    plans = original_plans()
    maps = {name: {(c['qid'], c['config']): c for c in p['cells']} for name, p in plans.items()}
    questions = read(LOCAL / 'questions.json'); manifest = read(OUT / 'input_manifest.json')
    cells = [make_cell(q, condition, (maps['v3'][q['id'], 'R_G32'], maps['list'][q['id'], 'q36_RL'], maps['v2'][q['id'], 'R_U32']), manifest)
             for q in questions for condition in CONDITIONS]
    for p, h in manifest['images'].items():
        if sha(p) != h: raise ValueError('Image changed before freeze')
    files = list(ROOT.glob('vsi_reason_pilot_v1*.py')) + list(ROOT.glob('test_vsi_reason_pilot_v1*.py'))
    files += [ROOT/n for n in ('analysis_v2_experiment.py', 'vsi_v1_runtime.py', 'vsi_v1_scoring.py',
                              'metric_tool_check_v1.py', 'vsi_v2_frames.py', 'vsi_objlist_v1_inputs.py', 'objlist_v1.py')]
    files += [OUT/n for n in ('PLAN.md','PLAN.sha256','PLAN_FREEZE.json','selection.json','input_manifest.json','FRAME_QA_REVIEW.md')]
    files += [LOCAL/'questions.json', lists.OUT/'object_lists.json']
    for label, root, stage in [('v2',v2.OUT,'test'),('v3',v3.OUT,'test'),('list',lists.OUT,'stage1')]:
        pub=root/f'{stage}_request_plan.json';files.extend([pub, Path(read(pub)['private_plan'])])
    # Byte hashes only. These answer-bearing inputs are forbidden to the runtime.
    analysis_files = [ROOT/'results/vsi_v2/local_data/test_pruned.parquet',
                      ROOT/'results/vsi_v3/paired_scores.json', ROOT/'results/vsi_objlist_v1/paired_scores.json']
    for q in questions:
        analysis_files += [ROOT/f'results/vsi_v3/local_data/experiment/runtime/responses/test_R_G32_{q["scene_name"]}_{q["id"]}.json',
                           ROOT/f'results/vsi_objlist_v1/local_data/runtime/responses/stage1_q36_RL_{q["scene_name"]}_{q["id"]}.json']
    save(OUT/'analysis_manifest.json',dict(sources={str(p):sha(p) for p in analysis_files},
         reference_access='Only after full RUN_CLOSED; filter the 265 development IDs'))
    files.append(OUT/'analysis_manifest.json')
    sources={str(p):sha(p) for p in sorted(set(files))}
    payload=dict(cells=cells, sources=sources, images=manifest['images'], endpoint=plans['v3']['endpoint'],
                 questions=265, budget_cny=30, prices=PRICES, seed=0)
    save(LOCAL/'request_plan.json',payload)
    save(OUT/'request_plan.json',dict(payload,cells=[{k:v for k,v in c.items() if k!='prompt'} for c in cells],
         private_plan=str(LOCAL/'request_plan.json'),private_plan_sha256=sha(LOCAL/'request_plan.json')))
    save(OUT/'freeze.json',dict(at=__import__('datetime').datetime.now().astimezone().isoformat(),sources=sources,
         request_plan_sha256=sha(OUT/'request_plan.json'),private_plan_sha256=sha(LOCAL/'request_plan.json'),
         images=manifest['images'], reference_values_read=False, api_calls=0))
    text(OUT/'freeze.sha256',sha(OUT/'freeze.json')+'  freeze.json\n')
    return load_plan()


def load_plan(verify_images=True):
    check_plan()
    if sha(OUT/'freeze.json') != (OUT/'freeze.sha256').read_text().split()[0]:
        raise ValueError('Frozen manifest changed')
    frozen=read(OUT/'freeze.json')
    if sha(OUT/'request_plan.json')!=frozen['request_plan_sha256'] or sha(LOCAL/'request_plan.json')!=frozen['private_plan_sha256']:
        raise ValueError('Request plan changed')
    plan=read(LOCAL/'request_plan.json')
    for p,h in frozen['sources'].items():
        if sha(p)!=h: raise ValueError('Frozen source changed: '+p)
    if verify_images:
        for p,h in frozen['images'].items():
            if sha(p)!=h: raise ValueError('Frozen image changed: '+p)
    lists.reject_references(plan['cells'])
    for c in plan['cells']:
        if canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'})!=c['cell_sha256']:
            raise ValueError('Frozen cell changed')
    return plan


if __name__=='__main__':
    if sys.argv[1]=='prepare': print(prepare())
    elif sys.argv[1]=='freeze': print({'cells':len(freeze()['cells'])})
    elif sys.argv[1]=='validate': print({'cells':len(load_plan()['cells'])})
