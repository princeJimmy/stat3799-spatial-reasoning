"""Select questions without targets, bind the old methods and freeze the exact new requests."""
from collections import Counter
from pathlib import Path
import hashlib
import random
import subprocess

import routed_confirm_v1 as router
import vsi_metric_confirm_v1_inputs as prior
import vsi_objlist_v1_inputs as lists
import vsi_v2_inputs as vsi
import vsi_v3_inputs as v3

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/routed_confirm_v1'
LOCAL = OUT / 'local_data'
HELD = {k: ROOT / ('results/vsi_metric_confirm_v' + str(k)) for k in (1, 2)}
DEV = ROOT / 'results/offline_fusion_v1'
FIELDS = ['id', 'dataset', 'scene_name', 'question_type', 'question', 'options']
BUDGET, PRICES, GEN = 10, {'q36': (2, 12)}, v3.GEN
read, sha, canonical_sha = vsi.read, vsi.sha, vsi.canonical_sha
save, text, verify = lists.save, lists.text, prior.verify_hashes
EXPECTED = {1: (85, 30, 69), 2: (96, 30, 76)}


def committed(name):
    file = OUT / name
    for rev in ('HEAD', 'origin/main'):
        data = subprocess.check_output(['git', 'show', f'{rev}:./results/routed_confirm_v1/{name}'], cwd=ROOT)
        if data != file.read_bytes():
            raise ValueError('Not committed and pushed as frozen: ' + name)


def verify_registration():
    for name in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256'):
        committed(name)
    if sha(OUT/'PREREGISTRATION.md') != (OUT/'PREREGISTRATION.sha256').read_text().split()[0]:
        raise ValueError('Preregistration changed')


def method_sources():
    original = read(DEV/'freeze.json')['sources']
    expected = {str(ROOT/p): original[p] for p in ('offline_fusion_v1.py', 'metric_tool_check_v2.py',
                'metric_tool_check_v1.py', 'spatial_scoring.py', 'run.py', 'vsi_v1_scoring.py')}
    coefficients = DEV/'final_coefficients.json'
    expected[str(coefficients)] = read(DEV/'RESULTS.sha256.json')[coefficients.name]
    old_lists = read(lists.OUT/'frozen_hashes.json')
    for name in ('objlist_v1.py', 'vsi_objlist_v1_inputs.py'):
        path = str(ROOT/name)
        expected[path] = old_lists[path]
    for d in HELD.values():
        method = read(d/'method_freeze.json')
        if method['synonyms_sha256'] != canonical_sha(router.metric.SYNONYMS):
            raise ValueError('Synonym map changed')
        for path, val in method['sources'].items():
            if path in expected and val != expected[path]:
                raise ValueError('Different historical methods: ' + path)
        sources = read(d/'freeze.json')['sources']
        for p in (d/'object_lists.json', d/'input_manifest.json', d/'local_data/questions.json', d/'tool_answers.json'):
            expected[str(p)] = sources[str(p)]
    verify(expected)
    if round(read(coefficients)['q36_R_G32'][router.ROOM]['coefficient'], 8) != router.ROOM_FACTOR:
        raise ValueError('Frozen B2 coefficient differs from development')
    return expected


def select():
    import pyarrow.parquet as pq
    question = {k: read(d/'local_data/questions.json')['test'] for k, d in HELD.items()}
    dev = read(vsi.LOCAL/'questions.json')['test']
    manifest = read(HELD[2]/'selection.json')
    scenes = manifest['excluded_scene_ids']
    if len(scenes) != 40 or len(set(scenes)) != 40 or len(question[1]) != 483 or len(dev) != 570:
        raise ValueError('Historical split size mismatch')
    other = pq.read_table(prior.REF, columns=FIELDS, filters=[('dataset', '==', 'scannet'),
            ('scene_name', 'in', scenes), ('question_type', '==', router.SIZE)]).to_pylist()
    question[2] = question[2] + other
    sets = {}
    for k, rows in question.items():
        lists.reject_references(rows)
        for q in rows:
            if router.template(q['question']) != (q['question_type'] if q['question_type'] in router.TASKS else 'other'):
                raise ValueError('Question label/template disagreement')
        sets[k] = sorted([q for q in rows if router.template(q['question']) in router.TASKS], key=lambda q: q['id'])
        counts = Counter(q['question_type'] for q in sets[k])
        if tuple(counts[t] for t in router.TASKS) != EXPECTED[k]:
            raise ValueError('Wrong holdout counts')
    ids = [q['id'] for rows in sets.values() for q in rows]
    if len(set(ids)) != len(ids) or set(ids).intersection(q['id'] for q in dev):
        raise ValueError('Repeated IDs or development overlap')
    lists.reject_references(dev)
    eligible = sorted([q for q in dev if router.template(q['question']) == router.SIZE], key=lambda q: q['id'])
    return sets, random.Random(0).sample(eligible, 5)


def make_cell(q, group, arm, manifest, objects):
    if router.template(q['question']) != router.SIZE or arm not in ('R', 'RL'):
        raise ValueError('Only size questions may be sent')
    phase = 'pilot' if group == 0 else 'test'
    frame_kind = 'R_U32' if group == 2 else 'R_G32'
    c = vsi.make_cell(q, phase, frame_kind, manifest['scenes'][q['scene_name']], manifest['images'])
    if len(c['images']) != 32:
        raise ValueError('Wrong frame count')
    if arm == 'RL':
        c['prompt'] = router.list_prompt(q, objects)
    reserve_input = 250 * len(c['images']) + len(c['prompt'].encode()) + 128
    if reserve_input > 32000:
        raise ValueError('Request outside frozen input tier')
    c.update(cell_id=f'{phase}_s{group}_q36_{arm}_{q["scene_name"]}_{q["id"]}', group=group,
             config='q36_' + arm, model_key='q36', arm=arm, generation=dict(GEN),
             prompt_sha256=hashlib.sha256(c['prompt'].encode()).hexdigest(),
             reserved_cost_microcny=reserve_input * 2 + 256 * 12)
    c.pop('cell_sha256')
    c['cell_sha256'] = canonical_sha(c)
    return c


def freeze():
    from vsi_v2_runtime import config
    verify_registration()
    sources = method_sources()
    sets, pilot = select()
    endpoint, _ = config()
    manifests = {k: read(d/'input_manifest.json') for k, d in HELD.items()}
    objects = {k: read(d/'object_lists.json')['lists'] for k, d in HELD.items()}
    plans = {'pilot': [], 'test': []}
    ids = {q['id'] for q in pilot}
    old_plan = lists.LOCAL/'stage1_request_plan.json'
    verify({str(old_plan): read(lists.OUT/'stage1_request_plan.json')['private_plan_sha256']})
    dev_cells = {c['qid']: c for c in read(old_plan)['cells'] if c['qid'] in ids and c['config'] == 'q36_RL'}
    for q in pilot:
        scene = q['scene_name']
        c = make_cell(q, 0, 'RL', manifests[1], objects[1][scene])
        if any(c[key] != dev_cells[q['id']][key] for key in ('prompt','images','image_sha256','generation')):
            raise ValueError('Pilot differs from original R+L')
        plans['pilot'].append(c)
    subjects, pools, baseline_files = [], {}, {}
    for k, rows in sets.items():
        old = read(HELD[k]/'RUN_CLOSED.json')['record_hashes']
        old_tools = {r['qid']: r for r in read(HELD[k]/'tool_answers.json')}
        for q in rows:
            qid, scene, task = q['id'], q['scene_name'], router.template(q['question'])
            objs = objects[k][scene]
            tool = router.metric.tool_answer(dict(q, question_type=task), objs)
            if task != router.SIZE and tool != old_tools[qid]:
                raise ValueError('Tool output differs from frozen holdout tool answer')
            pools[str(qid)] = router.fusion.candidate_record(tool)
            subject = dict(id=qid, group=k, scene_id=scene, task=task,
                           question_sha256=tool['question_sha256'], prompt_sha256=hashlib.sha256(vsi.prompt(q).encode()).hexdigest())
            frame_kind = 'R_G32' if k == 1 else 'R_U32'
            paths = manifests[k]['scenes'][scene][frame_kind]
            subject['ordered_image_hash'] = canonical_sha([manifests[k]['images'][p] for p in paths])
            if k == 1 or task != router.SIZE:
                path = HELD[k]/'local_data/runtime/responses'/f'baseline_q36_R_{scene}_{qid}.json'
                baseline_files[str(qid)] = dict(path=str(path), sha256=old[str(path)])
            if task == router.SIZE:
                for arm in (('RL',) if k == 1 else ('R','RL')):
                    plans['test'].append(make_cell(q, k, arm, manifests[k], objs))
            subjects.append(subject)
    if list(map(len, plans.values())) != [5, 221] or len(baseline_files) != 310:
        raise ValueError('Wrong new or reused cell counts')
    save(OUT/'selection.json', dict(subjects=subjects, pilot_ids=[q['id'] for q in pilot],
         reference_path=str(prior.REF), reference_sha256=read(HELD[2]/'selection.json')['parquet_sha256'],
         revision=read(HELD[2]/'selection.json')['revision'], scope='held-out IDs only after prediction closure'))
    save(OUT/'candidates.json', pools)
    save(OUT/'baseline_index.json', baseline_files)
    files = [*ROOT.glob('routed_confirm_v1*.py'), *ROOT.glob('test_routed_confirm_v1*.py')]
    files += [ROOT/n for n in ('vsi_v2_inputs.py','vsi_v3_inputs.py','vsi_v1_inputs.py','vsi_v1_analysis.py',
        'vsi_v1_runtime.py','vsi_v2_runtime.py','vsi_metric_confirm_v2_runtime.py','vsi_metric_confirm_v2_analysis.py',
        'analysis_v2_experiment.py','vsi_metric_confirm_v1_inputs.py')]
    files += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','DISCLOSURE.md','selection.json',
                               'baseline_index.json','candidates.json')]
    sources.update({str(p): sha(p) for p in files})
    hashes = {}
    for phase, cells in plans.items():
        images = {p: h for c in cells for p,h in zip(c['images'], c['image_sha256'], strict=True)}
        verify(images)
        private = LOCAL/f'{phase}_request_plan.json'
        public = OUT/private.name
        save(private, dict(phase=phase, endpoint=endpoint, sources=sources, images=images, cells=cells))
        save(public, dict(phase=phase, private_plan_sha256=sha(private), count=len(cells),
              cells=[{key:c[key] for key in ('cell_id','cell_sha256','qid','scene_id','group','arm',
                   'prompt_sha256','image_sha256','generation','reserved_cost_microcny')} for c in cells]))
        hashes[public.name] = sha(public)
        save(public.with_suffix('.sha256.json'), dict(sha256=sha(public)))
    save(OUT/'freeze.json', dict(sources=sources, synonyms_sha256=canonical_sha(router.metric.SYNONYMS),
         version_b_header_sha256=hashlib.sha256(lists.HEADER_R.encode()).hexdigest(), room_coefficient=router.ROOM_FACTOR,
         plan_sha256=hashes, budget_cny=BUDGET, prices=PRICES, new_cells=226, reused_baselines=310,
         source_commit='def851035aede505a2e79a51306efc092bc25bcf', targets_accessed_this_run=False))
    text(OUT/'freeze.sha256', sha(OUT/'freeze.json')+'  freeze.json\n')


def load_plan(phase, verify_images=True):
    if phase not in ('pilot','test'):
        raise ValueError('Invalid phase')
    freeze_file = OUT/'freeze.json'
    verify({str(freeze_file): (OUT/'freeze.sha256').read_text().split()[0]})
    frozen = read(freeze_file)
    public = OUT/f'{phase}_request_plan.json'
    verify({str(public): frozen['plan_sha256'][public.name]})
    path = LOCAL/public.name
    verify({str(path): read(public)['private_plan_sha256']})
    plan = read(path)
    if plan['sources'] != frozen['sources']:
        raise ValueError('Source manifest mismatch')
    verify(plan['sources'])
    if verify_images:
        verify(plan['images'])
    plan['sources'][str(freeze_file)] = sha(freeze_file)
    return plan


if __name__ == '__main__':
    freeze()
    print('Frozen:', [(phase, len(load_plan(phase)['cells'])) for phase in ('pilot','test')])
