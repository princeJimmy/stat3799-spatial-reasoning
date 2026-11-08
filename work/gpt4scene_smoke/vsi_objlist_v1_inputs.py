"""Answer-free object lists and byte-bound two-model VSI request plans."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import objlist_v1 as objects
import vsi_v2_inputs as v2
import vsi_v3_inputs as v3

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/vsi_objlist_v1'
LOCAL = OUT / 'local_data'
BUDGET = 38
MODELS = {'q3': dict(v2.GEN), 'q36': dict(v3.GEN)}
PRICES = {'q3': (1, 10), 'q36': (2, 12)}
ARMS = {'RL': 'R_G32', 'ML': 'M_N_32', 'TL': 'T_0'}
ORDER1 = [('q3', 'RL'), ('q3', 'TL'), ('q36', 'RL'), ('q36', 'TL')]
ORDER2 = [('q3', 'ML'), ('q36', 'ML')]
HEADER_M = objects.HEADER_COORDS
ID_DRAWN = 'Each ID equals the red number drawn on the images.'
ID_REFERENCE = 'The IDs are only for reference and are not drawn on the images.'
IMAGE_PRIORITY = '; when the list and the images disagree, trust the images'
HEADER_R = HEADER_M.replace(ID_DRAWN, ID_REFERENCE)
HEADER_T = HEADER_R.replace(IMAGE_PRIORITY, '')
HEADERS = {'ML': HEADER_M, 'RL': HEADER_R, 'TL': HEADER_T}
read, sha, canonical_sha = v2.read, v2.sha, v2.canonical_sha


def save(path, value):
    path = Path(path)
    data = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError('Immutable file would change: ' + str(path))
    else:
        with path.open('xb') as f:
            f.write(data)


def text(path, content):
    path = Path(path)
    if path.exists():
        if path.read_text() != content:
            raise ValueError('Immutable document would change: ' + str(path))
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x') as f:
            f.write(content)


def reject_references(value):
    if isinstance(value, dict):
        if {'ground_truth', 'answers', 'ref_captions', 'obj_id'} & value.keys():
            raise ValueError('Reference field forbidden in inputs')
        for v in value.values():
            reject_references(v)
    elif isinstance(value, list):
        for v in value:
            reject_references(v)


def block(rows, arm):
    original = objects.format_list(rows, coords=True)
    if not original.startswith(HEADER_M):
        raise ValueError('Original formatter header changed')
    return HEADERS[arm] + original[len(HEADER_M):]


def build_lists():
    from tokenizers import Tokenizer
    questions = read(v2.LOCAL / 'questions.json')
    reject_references(questions)
    scenes = sorted({r['scene_name'] for rows in questions.values() for r in rows})
    if len(scenes) != 45 or [len(questions[s]) for s in ('pilot', 'test')] != [10, 570]:
        raise ValueError('Unexpected frozen question projection')
    source_digest = read(objects.LISTS)['source_sha256']
    if sha(objects.ATTRS) != source_digest:
        raise ValueError('Mask3D prediction provenance changed')
    save(LOCAL / 'scene_only.json', [{'scene_id': s} for s in scenes])
    save(LOCAL / 'questions.json', questions)
    # Isolated module redirects only destinations and scene-ID inputs; build is unchanged.
    spec = importlib.util.spec_from_file_location('_objlist_original_builder', ROOT / 'objlist_v1.py')
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    original.DEV_SET = original.TEST_SET = LOCAL / 'scene_only.json'
    original.OUT = LOCAL / 'build'
    original.LISTS = original.OUT / 'object_lists.json'
    if not (OUT / 'object_lists.json').exists():
        original.build()
        save(OUT / 'object_lists.json', read(original.LISTS))
    lists = read(OUT / 'object_lists.json')
    if set(lists['lists']) != set(scenes) or lists['source_sha256'] != source_digest:
        raise ValueError('List provenance mismatch')
    text(OUT / 'object_lists.sha256', sha(OUT / 'object_lists.json') + '  object_lists.json\n')
    provenance = read(OUT / 'tokenizer_provenance.json')
    tokenizers = {}
    for model, p in provenance.items():
        if sha(p['path']) != p['sha256']:
            raise ValueError('Tokenizer changed')
        tokenizers[model] = Tokenizer.from_file(p['path'])
    stats = {}
    for scene, rows in lists['lists'].items():
        stats[scene] = dict(objects=len(rows), added_tokens={
            model: {arm: len(tok.encode(block(rows, arm) + '\n\n', add_special_tokens=False).ids)
                    for arm in ARMS} for model, tok in tokenizers.items()})
    save(OUT / 'list_statistics.json', dict(scenes=stats, token_definition='list block plus separator; offline family tokenizer estimate'))
    lines = ['# VSI 3D物体清单', '',
        '45个场景；调用原 objlist_v1.build，不读取参考答案或ScanNet真值。来源为GPT4Scene公开的Mask3D预测。',
        '沿用前100个有框实例、去除ceiling/floor/wall、同类中心距离<0.25米保留较低ID。去重前坐标按原函数保留两位小数，提示格式保留一位。',
        'M+L原样使用HEADER_COORDS；R+L仅替换编号说明；T+L另删除图像优先从句及其前导分号，其余文字不变。',
        '下表token是官方同系列开放模型tokenizer的离线估计（清单加两次换行），不是闭源API精确账单；试跑后用实际usage预测费用。', '',
        '| 场景 | 物体数 | q3 M/R/T token | q36 M/R/T token |', '|---|---:|---|---|']
    for scene, r in stats.items():
        fields = [' / '.join(str(r['added_tokens'][m][a]) for a in ('ML', 'RL', 'TL')) for m in MODELS]
        lines.append(f'| {scene} | {r["objects"]} | {fields[0]} | {fields[1]} |')
    lines += ['', 'object_lists.json SHA256：' + sha(OUT / 'object_lists.json'),
              'Mask3D源文件SHA256：' + source_digest,
              '模型预测坐标的物理准确性未用真值核验；清单可能误检、漏检，且不含墙和地板。']
    text(OUT / 'LISTS.md', '\n'.join(lines) + '\n')


def convert(cell, model, arm, phase, lists):
    if cell['config'] != ARMS[arm]:
        raise ValueError('Wrong image source condition')
    reject_references(cell)
    c = {k: v for k, v in cell.items() if k != 'cell_sha256'}
    c.update(cell_id=f'{phase}_{model}_{arm}_{cell["scene_id"]}_{cell["qid"]}',
             phase=phase, stage=phase, config=model + '_' + arm, model_key=model, arm=arm,
             source_cell_id=cell['cell_id'], source_prompt_sha256=cell['prompt_sha256'],
             generation=dict(MODELS[model]), prompt=block(lists[cell['scene_id']], arm) + '\n\n' + cell['prompt'])
    c['prompt_sha256'] = hashlib.sha256(c['prompt'].encode()).hexdigest()
    upper = 250 * len(c['images']) + len(c['prompt'].encode()) + 128
    if upper > 32000:
        raise ValueError('Input bound exceeds frozen lowest pricing tier')
    pi, po = PRICES[model]
    c['reserved_cost_microcny'] = upper * pi + 256 * po
    c['cell_sha256'] = canonical_sha(c)
    return c


def freeze():
    lists = read(OUT / 'object_lists.json')['lists']
    old = {s: v2.load_plan(s) for s in ('pilot', 'test')}
    # Validate both originals, including their exact images, before making new requests.
    for stage in ('pilot', 'test'):
        other = v3.load_plan(stage)
        lookup = {c['cell_id']: c for c in old[stage]['cells']}
        for c in other['cells']:
            for key in ('prompt', 'images', 'image_sha256'):
                if c[key] != lookup[c['cell_id']][key]:
                    raise ValueError('V2/V3 inputs disagree')
    save(OUT / 'selection.json', read(v2.OUT / 'selection.json'))
    analysis = dict(read(v2.OUT / 'analysis_manifest.json')['sources'])
    for p in (v2.OUT / 'paired_scores.json', v3.OUT / 'paired_scores.json'):
        analysis[str(p)] = sha(p)  # Bytes only. Scores remain unopened until run closes.
    save(OUT / 'analysis_manifest.json', dict(sources=analysis, reference_access='Only after RUN_CLOSED and all attempts settled'))
    files = list(ROOT.glob('vsi_objlist_v1*.py')) + list(ROOT.glob('test_vsi_objlist_v1*.py'))
    files += [ROOT / n for n in ('objlist_v1.py', 'vsi_v1_runtime.py', 'analysis_v2_experiment.py',
                                'vsi_v1_scoring.py', 'vsi_v1_analysis.py', 'vsi_v2_analysis.py')]
    files += [OUT / n for n in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256', 'object_lists.json',
                               'object_lists.sha256', 'tokenizer_provenance.json', 'selection.json', 'analysis_manifest.json')]
    files += [LOCAL / 'questions.json', objects.ATTRS]
    sources = {str(p): sha(p) for p in files}
    for stage, plan in old.items():
        sources.update(plan['sources'])
        for p in (v2.OUT / f'{stage}_request_plan.json', v2.LOCAL / f'{stage}_request_plan.json'):
            sources[str(p)] = sha(p)
    save(OUT / 'frozen_hashes.json', sources)
    for phase in ('pilot', 'stage1', 'stage2', 'test'):
        stage = 'pilot' if phase == 'pilot' else 'test'
        order = ORDER1 if phase == 'stage1' else ORDER2 if phase == 'stage2' else ORDER1 + ORDER2
        original = old[stage]
        lookup = {(c['qid'], c['config']): c for c in original['cells']}
        ids = list(dict.fromkeys(c['qid'] for c in original['cells']))
        cells = []
        for qid in ids:
            for model, arm in order:
                target_phase = phase if phase != 'test' else ('stage2' if arm == 'ML' else 'stage1')
                cells.append(convert(lookup[qid, ARMS[arm]], model, arm, target_phase, lists))
        images = {p: h for c in cells for p, h in zip(c['images'], c['image_sha256'], strict=True)}
        payload = dict(phase=phase, endpoint=original['endpoint'], sources=sources, images=images,
                       cells=cells, question_count=len(ids), budget_cny=BUDGET, prices=PRICES)
        private = LOCAL / f'{phase}_request_plan.json'
        save(private, payload)
        save(OUT / f'{phase}_request_plan.json', dict(payload, cells=[{k: v for k, v in c.items() if k != 'prompt'} for c in cells],
             private_plan=str(private), private_plan_sha256=sha(private)))
        save(OUT / f'{phase}_request_plan.sha256.json', dict(sha256=sha(OUT / f'{phase}_request_plan.json')))


def load_plan(phase, verify_images=True):
    if phase not in ('pilot', 'stage1', 'stage2', 'test'):
        raise ValueError('Unknown phase')
    public = OUT / f'{phase}_request_plan.json'
    if sha(public) != read(public.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Frozen public plan changed')
    pub = read(public)
    if sha(pub['private_plan']) != pub['private_plan_sha256']:
        raise ValueError('Frozen private plan changed')
    plan = read(pub['private_plan'])
    for p, h in plan['sources'].items():
        if sha(p) != h:
            raise ValueError('Frozen source changed: ' + p)
    if verify_images:
        for p, h in plan['images'].items():
            if sha(p) != h:
                raise ValueError('Frozen image changed: ' + p)
    for c in plan['cells']:
        if canonical_sha({k: v for k, v in c.items() if k != 'cell_sha256'}) != c['cell_sha256']:
            raise ValueError('Cell hash changed')
    return plan


if __name__ == '__main__':
    if sys.argv[1] == 'build':
        build_lists()
    elif sys.argv[1] == 'freeze':
        freeze()
    elif sys.argv[1] == 'validate':
        for phase in ('pilot', 'stage1', 'stage2', 'test'):
            print(phase, len(load_plan(phase)['cells']))
