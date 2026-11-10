"""Answer-free held-out confirmation; reuse metric v2 methods and VSI v2 inputs."""
import argparse
from collections import Counter
import hashlib
import importlib.util
from pathlib import Path
import random

import metric_tool_check_v2 as metric
import objlist_v1 as objects
import vsi_v2_inputs as v2
import vsi_v3_inputs as v3
from vsi_objlist_v1_inputs import save, text, reject_references

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/vsi_metric_confirm_v1'
LOCAL = OUT / 'local_data'
BUDGET = 20
MODELS = {'q3': dict(v2.GEN), 'q36': dict(v3.GEN)}
GEN = MODELS['q3']
PRICES = {'q3': (1, 10), 'q36': (2, 12)}
TASKS = ('object_abs_distance', 'room_size_estimation')
HINT = ('A 3D reconstruction of this room estimates the answer to be about {value} {unit}. '
        'This estimate can be wrong; use it together with the images.')
read, sha, canonical_sha = v2.read, v2.sha, v2.canonical_sha
REF = ROOT / 'results/vsi_v1/local_data/nyu-visionx__VSI-Bench/test_debiased.parquet'


def verify_hashes(sources):
    for path, expected in sources.items():
        if sha(path) != expected:
            raise ValueError('Frozen source/input changed: ' + path)


def method_freeze():
    prior = read(metric.OUT / 'freeze.json')
    chosen = [ROOT / name for name in ('metric_tool_check_v2.py', 'metric_tool_check_v1.py',
              'spatial_scoring.py', 'run.py', 'vsi_v1_scoring.py')]
    chosen += [metric.OUT / name for name in ('PLAN.md', 'PLAN.sha256', 'SOURCE_REVIEW_NOTE.md')]
    expected = {str(p): prior['sources'][str(p)] for p in chosen}
    verify_hashes(expected)
    expected[str(ROOT / 'objlist_v1.py')] = sha(ROOT / 'objlist_v1.py')
    expected[str(objects.ATTRS)] = read(ROOT / 'results/vsi_objlist_v1/object_lists.json')['source_sha256']
    verify_hashes(expected)
    # Idempotent immutable freeze, created before any held-out tool computation.
    path = OUT / 'method_freeze.json'
    if not path.exists():
        save(path, dict(at=metric.now(), sources=expected, synonyms=metric.SYNONYMS,
             synonyms_sha256=canonical_sha(metric.SYNONYMS), reference_values_read=False,
             source_commit='230b8a9b1dbb37fbcb14dcfae9688317b73826d6'))
    previous = read(path)
    if previous['sources'] != expected or previous['synonyms'] != metric.SYNONYMS:
        raise ValueError('Frozen metric method changed')
    return previous


def add_hint(prompt, estimate, task):
    if task not in TASKS or not estimate['covered']:
        raise ValueError('Hint requires a covered registered metric task')
    unit = 'meters' if task == TASKS[0] else 'square meters'
    return HINT.format(value=f'{estimate["answer"]:.2f}', unit=unit) + '\n\n' + prompt


def prepare():
    method_freeze()
    selection = read(ROOT / 'results/vsi_v1/selection.json')
    qp = ROOT / 'results/vsi_v1/local_data/questions.json'
    if sha(qp) != selection['answer_free_questions_sha256']:
        raise ValueError('Held-out question projection changed')
    test = read(qp)['test']
    dev = read(v2.LOCAL / 'questions.json')['test']
    reject_references(test); reject_references(dev)
    if len(test) != 483 or len(dev) != 570:
        raise ValueError('Wrong question counts')
    if {q['id'] for q in test} != {q['id'] for q in selection['splits']['test']}:
        raise ValueError('Wrong held-out identities')
    if {q['id'] for q in test} & {q['id'] for q in dev}:
        raise ValueError('Development/test overlap')
    scenes = sorted({q['scene_name'] for q in test + dev})
    save(LOCAL / 'scene_only.json', [{'scene_id': s} for s in scenes])
    spec = importlib.util.spec_from_file_location('_metric_confirm_lists', ROOT / 'objlist_v1.py')
    builder = importlib.util.module_from_spec(spec); spec.loader.exec_module(builder)
    builder.DEV_SET = builder.TEST_SET = LOCAL / 'scene_only.json'
    builder.OUT = LOCAL / 'list_build'; builder.LISTS = builder.OUT / 'object_lists.json'
    if not (OUT / 'object_lists.json').exists():
        builder.build()
        save(OUT / 'object_lists.json', read(builder.LISTS))
    lists = read(OUT / 'object_lists.json')
    old = read(ROOT / 'results/vsi_objlist_v1/object_lists.json')
    if lists['source_sha256'] != old['source_sha256']:
        raise ValueError('Mask3D provenance mismatch')
    for scene, rows in old['lists'].items():
        if lists['lists'][scene] != rows:
            raise ValueError('Existing scene object list changed')
    tool = [metric.tool_answer(q, lists['lists'][q['scene_name']]) for q in test if q['question_type'] in TASKS]
    save(OUT / 'tool_answers.json', tool)
    text(OUT / 'tool_answers.sha256', sha(OUT / 'tool_answers.json') + '  tool_answers.json\n')
    devtool = {q['id']: metric.tool_answer(q, lists['lists'][q['scene_name']]) for q in dev if q['question_type'] in TASKS}
    rng = random.Random(0); pilot = []
    for task in TASKS:
        eligible = sorted([q for q in dev if q['question_type'] == task and devtool[q['id']]['estimates']['V_unique']['covered']], key=lambda q: q['id'])
        pilot.extend(rng.sample(eligible, 5))
    save(OUT / 'pilot_tool_answers.json', [devtool[q['id']] for q in pilot])
    save(LOCAL / 'questions.json', dict(pilot=pilot, test=test))
    save(OUT / 'selection.json', dict(test=selection['splits']['test'], pilot=[dict(id=q['id'],scene_id=q['scene_name'],question_type=q['question_type']) for q in pilot],
         pilot_selection='random.Random(0), sorted IDs, 5 V_unique-covered distance then 5 covered area from 570 dev; no answers read',
         answer_free_questions_sha256=sha(LOCAL / 'questions.json')))
    original = read(v2.OUT / 'input_manifest.json')
    frozen = read(v2.LOCAL / 'test_request_plan.json')['sources']
    for p in (v2.OUT/'input_manifest.json', v2.OUT/'FRAME_MATCH.md', v2.OUT/'frame_match.json'):
        verify_hashes({str(p): frozen[str(p)]})
    images, entries, sources = {}, {}, {}
    for scene in scenes:
        entry = original['scenes'][scene]
        paths = v2.images_for(entry, 'R_G32')
        match_path = v2.OUT / 'frame_matches' / (scene + '.json')
        verify_hashes({str(match_path): frozen[str(match_path)]})
        match = read(match_path)
        ordered = sorted(match['frames'], key=lambda r: (r['video_frame'], r['position']))
        if match['unmatched'] or len(paths) != 32 or paths != [r['image']['path'] for r in ordered]:
            raise ValueError('Frame alignment/order failed')
        sources[str(match_path)] = sha(match_path)
        for p in paths:
            images[p] = original['images'][p]
        entries[scene] = dict(R_G32=paths, video_frame_indices=[r['video_frame'] for r in ordered])
    verify_hashes(images)
    save(OUT / 'input_manifest.json', dict(scenes=entries,images=images,alignment_sources=sources,
         processing='Unchanged vsi_v2 R_G32 image bytes: RGB, PIL NEAREST max side 512, JPEG95, chronological; no BEV',newly_extracted_frames=0))
    counts = {task:dict(n=sum(q['question_type']==task for q in test),
        covered_unique=sum(r['question_type']==task and r['estimates']['V_unique']['covered'] for r in tool),
        covered_largest=sum(r['question_type']==task and r['estimates']['V_largest']['covered'] for r in tool)) for task in TASKS}
    save(OUT / 'preflight.json', dict(at=read(OUT/'method_freeze.json')['at'],test_questions=len(test),scenes=len(scenes),
         reused_list_scenes=len(old['lists']),new_list_scenes=sorted(set(scenes)-set(old['lists'])),
         metric_counts=counts,baseline_requests=966,hint_requests=2*sum(v['covered_unique'] for v in counts.values()),pilot_requests=20,
         image_files=len(images),all_images_verified=True,reference_values_read=False))
    text(OUT / 'INPUTS.md', '# 输入与方法核对\n\n'
         '483题与vsi_v1正式题ID完全一致，和570开发题不相交。85道距离题、30道面积题；尺寸题不参与工具干预。\n\n'
         '46个场景的1472张R_G32全部复用vsi_v2已核实图像，顺序和SHA256一致，没有重新抽帧。旧SSIM检查46/46场景通过，0/1472帧对不上。\n\n'
         '46场景清单用原objlist_v1.build构建，45个已有场景逐实例与vsi_objlist_v1清单相同；scene0621_00用同一预测源和函数补齐。该场景没有距离题，含1道面积题。方法计算直接调用原metric_tool_check_v2.tool_answer。\n\n'
         '提示干预及主HYB用V_unique；V_largest仅离线次要分析。工具值为0仍算覆盖。提示保留两位小数，HYB沿用完整工具精度。\n')
    print(read(OUT / 'preflight.json'))


def make_cell(q, phase, model, arm, manifest, tools):
    c = v2.make_cell(q, phase, 'R_G32', manifest['scenes'][q['scene_name']], manifest['images'])
    c.pop('cell_sha256')
    if arm == 'H':
        c['prompt'] = add_hint(c['prompt'], tools[q['id']]['estimates']['V_unique'], q['question_type'])
    elif arm != 'R':
        raise ValueError('Unknown request arm')
    c.update(cell_id=f'{phase}_{model}_{arm}_{q["scene_name"]}_{q["id"]}',config=model+'_'+arm,
             model_key=model,arm=arm,generation=dict(MODELS[model]))
    c['prompt_sha256'] = hashlib.sha256(c['prompt'].encode()).hexdigest()
    upper = 250*len(c['images']) + len(c['prompt'].encode()) + 128
    if upper > 32000: raise ValueError('Input reservation tier exceeded')
    pi, po = PRICES[model]
    c['reserved_cost_microcny'] = upper*pi + 256*po
    c['cell_sha256'] = canonical_sha(c)
    return c


def freeze():
    from vsi_v2_runtime import config
    method_freeze()
    endpoint, _ = config()
    questions = read(LOCAL/'questions.json'); reject_references(questions)
    manifest = read(OUT/'input_manifest.json')
    tools = {r['qid']: r for r in read(OUT/'tool_answers.json')}
    pilot_tools = {r['qid']: r for r in read(OUT/'pilot_tool_answers.json')}
    plans = {}
    for phase in ('pilot','baseline','hint','test'):
        rows = questions['pilot' if phase=='pilot' else 'test']
        cells = []
        for q in rows:
            arms = ('H',) if phase=='pilot' else ('R',) if phase=='baseline' else ('H',) if phase=='hint' else ('R','H')
            for arm in arms:
                if arm=='H' and phase!='pilot' and (q['id'] not in tools or not tools[q['id']]['estimates']['V_unique']['covered']): continue
                target = phase if phase!='test' else ('baseline' if arm=='R' else 'hint')
                cells.extend(make_cell(q,target,m,arm,manifest,pilot_tools if phase=='pilot' else tools) for m in MODELS)
        plans[phase]=cells
    files = list(ROOT.glob('vsi_metric_confirm_v1*.py')) + list(ROOT.glob('test_vsi_metric_confirm_v1*.py'))
    files += [ROOT/n for n in ('objlist_v1.py','vsi_v1_runtime.py','analysis_v2_experiment.py','vsi_v1_analysis.py',
          'vsi_v1_scoring.py','vsi_v2_inputs.py','vsi_v1_inputs.py','vsi_v1_feasibility.py','vsi_v2_prepare.py','vsi_v3_inputs.py',
          'vsi_v2_runtime.py','vsi_objlist_v1_inputs.py','vsi_objlist_v1_workflow.py')]
    files += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','method_freeze.json','tool_answers.json',
          'tool_answers.sha256','pilot_tool_answers.json','object_lists.json','selection.json','preflight.json','INPUTS.md','input_manifest.json')]
    files += [LOCAL/'questions.json', ROOT/'results/vsi_v1/selection.json',ROOT/'results/vsi_v2/selection.json',v2.OUT/'FRAME_MATCH.md',v2.OUT/'input_manifest.json']
    sources = dict(read(OUT/'method_freeze.json')['sources'])
    sources.update(manifest['alignment_sources'])
    sources.update({str(p):sha(p) for p in files})
    selection = read(ROOT/'results/vsi_v1/selection.json')
    if sha(REF)!=selection['source_parquet_sha256']:raise ValueError('Reference file byte hash changed')
    save(OUT/'analysis_manifest.json',dict(reference_path=str(REF),reference_sha256=sha(REF),
         access='Reference column only after all formal cells terminal and RUN_CLOSED; filter exact483 IDs before materializing answers'))
    sources[str(OUT/'analysis_manifest.json')]=sha(OUT/'analysis_manifest.json')
    freeze_path=OUT/'freeze.json'
    if not freeze_path.exists():
        save(freeze_path,dict(at=metric.now(),sources=sources,images=manifest['images'],synonyms=metric.SYNONYMS,
             synonyms_sha256=canonical_sha(metric.SYNONYMS),tool_answers_sha256=sha(OUT/'tool_answers.json'),
             reference_values_read=False,budget_cny=BUDGET,prices=PRICES,pilot=20,formal=len(plans['test'])))
    if read(freeze_path)['sources']!=sources:raise ValueError('Frozen source list would change')
    sources=dict(sources,**{str(freeze_path):sha(freeze_path)})
    for phase,cells in plans.items():
        payload=dict(phase=phase,endpoint=endpoint,sources=sources,images=manifest['images'],cells=cells,
                     question_count=len({c['qid'] for c in cells}),budget_cny=BUDGET,prices=PRICES)
        private=LOCAL/f'{phase}_request_plan.json'; save(private,payload)
        public=OUT/f'{phase}_request_plan.json'
        save(public,dict(payload,cells=[{k:v for k,v in c.items() if k!='prompt'} for c in cells],private_plan=str(private),private_plan_sha256=sha(private)))
        save(public.with_suffix('.sha256.json'),dict(sha256=sha(public)))
    text(OUT/'freeze.sha256',sha(freeze_path)+'  freeze.json\n')
    print({p:len(c) for p,c in plans.items()})


def load_plan(phase, verify_images=True):
    if phase not in ('pilot','baseline','hint','test'):raise ValueError('Unknown phase')
    public=OUT/f'{phase}_request_plan.json'
    verify_hashes({str(public):read(public.with_suffix('.sha256.json'))['sha256']})
    pub=read(public); verify_hashes({pub['private_plan']:pub['private_plan_sha256']})
    plan=read(pub['private_plan']); verify_hashes(plan['sources'])
    if verify_images:verify_hashes(plan['images'])
    for c in plan['cells']:
        if canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'})!=c['cell_sha256']:raise ValueError('Cell hash changed')
    return plan


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('prepare','freeze','validate')); a=p.parse_args()
    if a.action=='prepare':prepare()
    elif a.action=='freeze':freeze()
    else:
        for phase in ('pilot','baseline','hint','test'):print(phase,len(load_plan(phase)['cells']))
