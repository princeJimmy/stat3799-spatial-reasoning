"""Reference-free selection, archived baseline provenance and bound R_U32 requests."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import random
import subprocess

import router_ext_screen_v1 as ext
import routed_confirm_v1_inputs as previous
import vsi_metric_confirm_v2_inputs as uniform
import vsi_v2_inputs as vsi
from vsi_objlist_v1_inputs import reject_references, save, text

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/router_v2_confirm_v1'
LOCAL = OUT / 'local_data'
HELD = previous.HELD
ROUTES = {'q3': ROOT/'results/routed_confirm_q3_v1', 'q36': ROOT/'results/routed_confirm_v1'}
BASE_COMMIT = 'c4c285dd4064a9bbe958c3b4bbdc728a19502a0f'
REG_HASH = '4998cbcfff7e830f53184d24feab3df8ed028658493e0720a65787fe9471f453'
BUDGET, MODELS, PRICES, GEN = 6, uniform.MODELS, uniform.PRICES, uniform.GEN
REL, SIZE, DIST, ROOM = ext.REL, ext.SIZE, ext.DIST, ext.ROOM
TASKS = (REL, SIZE, DIST, ROOM)
EXPECTED = {1: (47, 69, 85, 30), 2: (58, 76, 96, 30)}
read, sha, canonical_sha, verify = previous.read, previous.sha, previous.canonical_sha, previous.verify
require = ext.require


def git_blob(path, revision=BASE_COMMIT):
    spec = revision + ':./' + str(path.relative_to(ROOT))
    return subprocess.check_output(['git','rev-parse',spec],cwd=ROOT,text=True).strip()


def git_file_matches(path, revision):
    digest = subprocess.check_output(['git','hash-object',str(path)],cwd=ROOT,text=True).strip()
    require(digest == git_blob(path, revision), f'File differs from {revision}: {path.name}')


def registration():
    require(sha(OUT/'PREREGISTRATION.md') == REG_HASH and
            (OUT/'PREREGISTRATION.sha256').read_text().split() == [REG_HASH,'PREREGISTRATION.md'],
            'Preregistration hash mismatch')
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256','DISCLOSURE.md'):
        for rev in ('HEAD','origin/main'):
            git_file_matches(OUT/name,rev)


def method_sources():
    screen = ext.OUT/'freeze.json'
    hist = ROUTES['q3']/'freeze.json'
    for p in (screen,hist):
        git_file_matches(p, BASE_COMMIT)
        require(sha(p) == p.with_suffix('.sha256').read_text().split()[0], 'Upstream freeze differs')
    old, route = read(screen), read(hist)
    sources = {str(screen):sha(screen), str(hist):sha(hist)}
    for name in ('router_ext_screen_v1.py','metric_tool_check_v2.py','metric_tool_check_v1.py',
                 'spatial_scoring.py','run.py','vsi_v1_scoring.py'):
        expected = old['sources'][name]
        if name != 'router_ext_screen_v1.py':
            require(route['sources'][str(ROOT/name)] == expected, 'Inconsistent frozen source ' + name)
        sources[str(ROOT/name)] = expected
    for name in ('offline_fusion_v1.py','routed_confirm_v1.py','routed_confirm_q3_v1_inputs.py',
                 'objlist_v1.py','vsi_objlist_v1_inputs.py'):
        sources[str(ROOT/name)] = route['sources'][str(ROOT/name)]
    coeff = ROOT/route['room_coefficient_provenance']['file']
    sources[str(coeff)] = route['room_coefficient_provenance']['sha256']
    require(route['room_coefficient']==.75 and round(read(coeff)['q3_R_G32'][ROOM]['coefficient'],8)==.75,
            'Area coefficient differs')
    require(canonical_sha(ext.matching.SYNONYMS) == route['synonyms_sha256'], 'Synonyms differ')
    for directory in HELD.values():
        for name in ('object_lists.json','input_manifest.json','local_data/questions.json'):
            p = directory/name
            sources[str(p)] = route['sources'][str(p)]
    for d in ROUTES.values():
        for name in ('predictions.sha256','selection.json','RUN_CLOSED.json'):
            p = d/name
            git_file_matches(p,BASE_COMMIT)
            sources[str(p)]=sha(p)
        sources[str(d/'predictions.json')]=(d/'predictions.sha256').read_text().split()[0]
    for name in ('results/vsi_v2/input_manifest.json','results/vsi_v2/selection.json',
                 'results/vsi_metric_confirm_v2/selection.json','results/vsi_metric_confirm_v1/RUN_CLOSED.json'):
        p=ROOT/name
        git_file_matches(p,BASE_COMMIT)
        sources[str(p)] = sha(p)
    sources[str(vsi.LOCAL/'questions.json')]=read(vsi.OUT/'selection.json')['answer_free_questions_sha256']
    verify(sources)
    return sources


def select():
    import pyarrow.parquet as pq
    first = read(HELD[1]/'local_data/questions.json')['test']
    dev = read(vsi.LOCAL/'questions.json')['test']
    scans = read(HELD[2]/'selection.json')['excluded_scene_ids']
    require(len(first)==483 and len(dev)==570 and len(set(scans))==len(scans)==40, 'Unexpected source cohort')
    second = pq.read_table(uniform.REF,columns=previous.FIELDS, filters=[
        ('dataset','=','scannet'),('scene_name','in',scans),('question_type','in',list(TASKS))]).to_pylist()
    groups = {1:sorted([q for q in first if q['question_type'] in TASKS],key=lambda q:q['id']),
              2:sorted(second,key=lambda q:q['id'])}
    for n,qs in groups.items():
        reject_references(qs)
        counts=Counter(q['question_type'] for q in qs)
        require(tuple(counts[t] for t in TASKS)==EXPECTED[n], 'Question counts changed')
    ids=[q['id'] for qs in groups.values() for q in qs]
    require(len(set(ids))==len(ids) and not set(ids).intersection(q['id'] for q in dev), 'Split overlap')
    require(all(q['scene_name'] in scans for q in second), 'Full scan ID mismatch')
    reject_references(dev)
    valid=sorted((q for q in dev if q['question_type']==REL),key=lambda q:q['id'])
    return groups, random.Random(0).sample(valid,5)


def evidence(q,objects):
    t=q['question_type']
    names,letters=ext.parse_template(t,q['question'],q['options'])
    records=[ext.matching.category_record(name,objects) for name in names]
    roles=[dict(category=r['category'],alignment=r['alignment'],
                ids=r['matched_instance_ids'],components=[c['component_id'] for c in r['components']]) for r in records]
    if t==REL:
        geometries=ext.choice_evidence(t,names,records,letters)
        candidate,reason=ext.choice_method(geometries,'A_min')
        return dict(roles=roles,answer=candidate,reason=reason,geometry=geometries)
    require(t==SIZE,'Incorrect geometric task')
    return dict(roles=roles,components=records[0]['components'] if records else [])


def verify_cell(c, row, phase, model, paths, images):
    require(row['question_type']==REL and row['options'], 'Only relative distance may be requested')
    require(c['stage']==phase and c['qid']==row['id'] and c['scene_id']==row['scene_name'] and
            c['question_type']==REL and c['model_key']==model and c['arm']=='R' and
            c['generation']==MODELS[model] and c['generation']['enable_thinking'] is False and
            c['generation']['max_tokens']==256 and c['prompt']==vsi.prompt(row) and
            c['images']==paths and len(paths)==32 and c['image_sha256']==[images[p] for p in paths],
            'Uniform images, generation or prompt differ')
    reject_references(c)
    require(c['cell_sha256']==canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'}),'Cell digest mismatch')


def make_plan(qs,phase,manifest):
    cells=[]
    for q in qs:
        for m in MODELS:
            c=uniform.make_cell(q,phase,m,'R',manifest,{})
            verify_cell(c,q,phase,m,manifest['scenes'][q['scene_name']]['R_U32'],manifest['images'])
            cells.append(c)
    return cells


def freeze():
    from vsi_v2_runtime import config
    registration()
    sources=method_sources()
    groups,pilot=select()
    manifests={g:read(d/'input_manifest.json') for g,d in HELD.items()}
    boxes={g:read(d/'object_lists.json')['lists'] for g,d in HELD.items()}
    old={m:{r['qid']:r for r in read(d/'predictions.json')} for m,d in ROUTES.items()}
    paths={str(d):read(d/'RUN_CLOSED.json')['record_hashes'] for d in (HELD[1],*ROUTES.values())}
    subjects=[]; tools={}; historic={}
    for g,qs in groups.items():
        index=manifests[g]
        for q in qs:
            qid,task,scene=q['id'],q['question_type'],q['scene_name']
            frames=index['scenes'][scene]['R_G32' if g==1 else 'R_U32']
            require(len(frames)==32,'Historical baseline frame count changed')
            subjects.append(dict(qid=qid,group=g,scene=scene,task=task,
                                 prompt_sha256=hashlib.sha256(vsi.prompt(q).encode()).hexdigest(),
                                 ordered_image_hash=canonical_sha([index['images'][p] for p in frames])))
            if task in (REL,SIZE):
                tools[str(qid)]=evidence(q,boxes[g][scene])
            for m in MODELS:
                if task!=REL:
                    previous_row=old[m][qid]
                    require((previous_row['group'],previous_row['task'],previous_row['scene'])==(g,task,scene),
                            'Prior routed holdout differs')
                if not (task in (REL,SIZE) and (g==1 or task==SIZE)):
                    continue
                directory=HELD[1] if g==1 else ROUTES[m]
                cell_id=f'baseline_{m}_R_{scene}_{qid}' if g==1 else previous_row['baseline_cell']
                path=directory/'local_data/runtime/responses'/(cell_id+'.json')
                digest=paths[str(directory)][str(path)]
                require(sha(path)==digest,'Archived baseline changed')
                historic[f'{m}_{qid}']=dict(path=str(path),sha256=digest)
    endpoint,_=config()
    formal=[q for q in groups[2] if q['question_type']==REL]
    plans={'pilot':make_plan(pilot,'pilot',read(vsi.OUT/'input_manifest.json')),
           'test':make_plan(formal,'test',manifests[2])}
    require([len(plans[p]) for p in ('pilot','test')]==[10,116], 'Wrong new request count')
    local_qs={'pilot':pilot,'test':formal}
    save(LOCAL/'questions.json',local_qs)
    save(OUT/'selection.json',dict(subjects=subjects,pilot_ids=[q['id'] for q in pilot],
        revision=read(HELD[2]/'selection.json')['revision'],counts_by_group={k:dict(zip(TASKS,v)) for k,v in EXPECTED.items()},
        reference_expected_sha256=read(HELD[2]/'selection.json')['parquet_sha256'],
        source_of_imported_scores=str((ROUTES['q3']/'per_question.json').relative_to(ROOT)),
        prior_score_git_blob=git_blob(ROUTES['q3']/'per_question.json')))
    text(OUT/'SELECTION.md','# 题目与请求清单\n\n| 批次 | 相对距离 | 尺寸 | 绝对距离 | 面积 | 四类合计 | 新增正式调用 |\n'
         '|---|---:|---:|---:|---:|---:|---:|\n| 1 | 47 | 69 | 85 | 30 | 231 | 0 |\n'
         '| 2 | 58 | 76 | 96 | 30 | 260 | 116 |\n\n第一批从 483 题中选取，相对距离分布在 17 个场景。'
         '第二批使用指定的 40 个完整扫描 ID，相对距离分布在 24 个场景。两模型各新增 58 个正式格。'
         '试跑 5 个开发题 ID 为 '+', '.join(str(q['id']) for q in pilot)+'，共 10 格。选题只投影题面与身份字段。\n')
    save(OUT/'candidates.json',tools)
    save(OUT/'baseline_index.json',historic)
    track=[ROOT/n for n in ('router_v2_confirm_v1_inputs.py','router_v2_confirm_v1_runtime.py',
           'vsi_v2_inputs.py','vsi_v3_inputs.py','vsi_v1_inputs.py','vsi_metric_confirm_v2_inputs.py',
           'vsi_metric_confirm_v1_inputs.py','vsi_v1_runtime.py','vsi_v2_runtime.py','vsi_metric_confirm_v2_runtime.py',
           'analysis_v2_experiment.py','vsi_v1_analysis.py','vsi_metric_confirm_v2_analysis.py')]
    track += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','DISCLOSURE.md','SELECTION.md',
                              'selection.json','candidates.json','baseline_index.json','local_data/questions.json')]
    sources.update({str(p):sha(p) for p in track})
    hashes={}
    for phase,cells in plans.items():
        images={p:h for c in cells for p,h in zip(c['images'],c['image_sha256'],strict=True)}
        verify(images)
        raw=LOCAL/f'{phase}_request_plan.json'; public=OUT/raw.name
        save(raw,dict(phase=phase,endpoint=endpoint,sources=sources,images=images,cells=cells))
        save(public,dict(phase=phase,private_plan_sha256=sha(raw),cells=[
            {k:c[k] for k in ('cell_id','cell_sha256','qid','scene_id','model_key','generation','image_sha256',
                               'prompt_sha256','reserved_cost_microcny')} for c in cells]))
        hashes[phase]=sha(public)
        save(public.with_suffix('.sha256.json'),dict(sha256=sha(public)))
    save(OUT/'freeze.json',dict(sources=sources,plan_sha256=hashes,budget_cny=BUDGET,prices=PRICES,
        room_factor=.75,synonyms_sha256=canonical_sha(ext.matching.SYNONYMS),start_commit=BASE_COMMIT,
        primary_models=['q3','q3'],new_cells={'pilot':10,'test':116},references_read=False))
    text(OUT/'freeze.sha256',sha(OUT/'freeze.json')+'  freeze.json\n')


def load_plan(phase,verify_images=True):
    require(phase in ('pilot','test'),'Unknown phase')
    frozen=read(OUT/'freeze.json')
    require((OUT/'freeze.sha256').read_text().split()==[sha(OUT/'freeze.json'),'freeze.json'],'Freeze changed')
    public=OUT/f'{phase}_request_plan.json'; raw=LOCAL/public.name
    require(frozen['plan_sha256'][phase]==sha(public)==read(public.with_suffix('.sha256.json'))['sha256'] and
            sha(raw)==read(public)['private_plan_sha256'],'Request plan changed')
    plan=read(raw)
    require(plan['sources']==frozen['sources'],'Source manifest changed')
    verify(plan['sources'])
    if verify_images: verify(plan['images'])
    return plan


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('freeze','validate'))
    action=parser.parse_args().action
    if action=='freeze':
        freeze()
    else:
        registration()
        for phase in ('pilot','test'):
            print(phase,len(load_plan(phase)['cells']))
