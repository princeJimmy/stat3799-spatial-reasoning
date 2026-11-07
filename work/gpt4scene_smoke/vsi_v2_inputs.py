"""Frozen v2 answer-free requests; exact v1 prompt/generation and existing M/U bytes."""
from pathlib import Path
import hashlib
import sys

import vsi_v1_inputs as v1
import vsi_v2_prepare as p

ROOT,OUT,LOCAL=p.ROOT,p.OUT,p.LOCAL
read,save,sha=p.read,p.save,p.sha
GEN=v1.GEN
prompt=v1.prompt
canonical_sha=v1.canonical_sha
CONDITIONS=('M_N_32','U_N_32','R_G32','R_U32','T_0')
EXPECTED_IMAGES=(32,32,32,32,0)
BUDGET_CNY=25


def images_for(entry,condition):
    if condition not in CONDITIONS:raise ValueError('Unknown condition')
    if condition in ('M_N_32','U_N_32'):return v1.images_for(entry,condition)
    if condition=='T_0':return []
    return list(entry[condition])


def prepare():
    from vsi_v2_frames import verify_protocol
    verify_protocol()
    if not read(OUT/'frame_match.json')['gate']['passed']:raise ValueError('Frame alignment gate failed')
    old=read(ROOT/'results/vsi_v1/input_manifest.json')
    old_qa=read(ROOT/'results/vsi_v1/marker_qa.json')
    if not old_qa['summary']['passed']:raise ValueError('Old marker quality gate failed')
    scenes={};images={};provenance={}
    for scene,entry in old['scenes'].items():
        match=read(OUT/'frame_matches'/f'{scene}.json')
        if match['unmatched']:
            # No silent per-question replacement: an incomplete RG32 cannot be sent.
            raise ValueError('Gate passed overall, but scene has unmatched inputs; require explicit amendment: '+scene)
        chosen=sorted(match['frames'],key=lambda r:(r['video_frame'],r['position']))
        new=dict(entry,R_G32=[r['image']['path'] for r in chosen],R_U32=[r['image']['path'] for r in match['uniform']])
        scenes[scene]=new
        for condition in ('M_N_32','U_N_32'):
            for path in images_for(new,condition):
                if sha(path)!=old['images'][path]:raise ValueError('V1 image bytes changed')
                images[path]=old['images'][path]
        for row in chosen+match['uniform']:
            path=row['image']['path']
            if sha(path)!=row['image']['sha256']:raise ValueError('Raw extracted image changed')
            images[path]=row['image']['sha256']
        provenance[scene]=dict(rg32_original_positions_in_video_order=[r['position'] for r in chosen],
            rg32_video_indices=[r['video_frame'] for r in chosen],ru32_video_indices=[r['video_frame'] for r in match['uniform']],
            duplicates=match['duplicate_selected_video_indices'],inversions_before_sort=match['inversions'])
    save(OUT/'input_manifest.json',dict(scenes=scenes,images=images,alignment=provenance,
        conditions=list(CONDITIONS),image_counts=dict(zip(CONDITIONS,EXPECTED_IMAGES)),
        old_marker_quality_sha256=sha(ROOT/'results/vsi_v1/marker_qa.json'),
        order='Chronological video indices; M/U preserve exact v1 order; no BEV.'))


def make_cell(row,stage,condition,entry,images):
    if 'ground_truth' in row:raise ValueError('Reference in inference row')
    paths=images_for(entry,condition);text=prompt(row)
    cell=dict(cell_id=f'{stage}_{condition}_{row["scene_name"]}_{row["id"]}',stage=stage,phase=stage,
        config=condition,scene_id=row['scene_name'],qid=row['id'],question_type=row['question_type'],
        task=v1.f.task_group(row['question_type']),prompt=text,prompt_sha256=hashlib.sha256(text.encode()).hexdigest(),
        images=paths,image_sha256=[images[path] for path in paths],generation=GEN,
        reserved_cost_microcny=250*len(paths)+len(text.encode())+128+256*10)
    cell['cell_sha256']=canonical_sha(cell)
    return cell


def freeze():
    from vsi_v2_runtime import config
    endpoint,_=config()
    manifest=read(OUT/'input_manifest.json');selection=read(OUT/'selection.json')
    if sha(LOCAL/'questions.json')!=selection['answer_free_questions_sha256']:raise ValueError('Answer-free question projection changed')
    questions=read(LOCAL/'questions.json')
    files=list(ROOT.glob('vsi_v2*.py'))+list(ROOT.glob('test_vsi_v2*.py'))
    files += [ROOT/n for n in ('vsi_v1_inputs.py','vsi_v1_runtime.py','vsi_v1_scoring.py','vsi_v1_analysis.py',
        'vsi_v1_feasibility.py','analysis_v2_experiment.py','factors_v1.py','factors_v1_prepare.py','marker_removal.py','run.py')]
    files += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','selection.json','SELECTION.md',
        'frame_matching_protocol.json','frame_match.json','FRAME_MATCH.md','frame_contact_sheet.jpg',
        'input_manifest.json','video_manifest.json','analysis_manifest.json')]
    files += list((OUT/'frame_matches').glob('*.json'))
    files += [LOCAL/'questions.json',ROOT/'results/vsi_v1/input_manifest.json',ROOT/'results/vsi_v1/marker_qa.json']
    sources={str(path):sha(path) for path in sorted(set(files))}
    for path,digest in manifest['images'].items():
        if sha(path)!=digest:raise ValueError('Prepared input changed')
    for stage,rows in questions.items():
        cells=[make_cell(row,stage,condition,manifest['scenes'][row['scene_name']],manifest['images']) for row in rows for condition in CONDITIONS]
        plan=dict(stage=stage,endpoint=endpoint,sources=sources,images=manifest['images'],cells=cells,
            budget_cny=BUDGET_CNY,question_count=len(rows),conditions=list(CONDITIONS))
        private=LOCAL/f'{stage}_request_plan.json';save(private,plan)
        public=dict(plan,cells=[{k:v for k,v in c.items() if k!='prompt'} for c in cells],
                    private_plan_sha256=sha(private),private_plan=str(private))
        save(OUT/f'{stage}_request_plan.json',public)
        save(OUT/f'{stage}_request_plan.sha256.json',dict(sha256=sha(OUT/f'{stage}_request_plan.json')))


def load_plan(stage,verify_images=True):
    if stage not in ('pilot','test'):raise ValueError('Invalid stage')
    path=OUT/f'{stage}_request_plan.json'
    if sha(path)!=read(path.with_suffix('.sha256.json'))['sha256']:raise ValueError('Public plan changed')
    public=read(path)
    if sha(public['private_plan'])!=public['private_plan_sha256']:raise ValueError('Answer-free private plan changed')
    plan=read(public['private_plan'])
    for name,digest in plan['sources'].items():
        if sha(name)!=digest:raise ValueError('Frozen source changed: '+name)
    if verify_images:
        for name,digest in plan['images'].items():
            if sha(name)!=digest:raise ValueError('Frozen image changed: '+name)
    previous=[]
    for index,cell in enumerate(plan['cells']):
        if canonical_sha({k:v for k,v in cell.items() if k!='cell_sha256'})!=cell['cell_sha256']:raise ValueError('Cell changed')
        if cell['config']!=CONDITIONS[index%5] or len(cell['images'])!=EXPECTED_IMAGES[index%5]:raise ValueError('Condition/image count changed')
        if cell['generation']!=GEN or 'ground_truth' in cell:raise ValueError('Reference leakage or generation changed')
        if index%5==0:previous=[cell['qid'],cell['prompt']]
        if previous!=[cell['qid'],cell['prompt']]:raise ValueError('Same-question five conditions must be consecutive with identical prompt')
    return plan


if __name__=='__main__':
    action=sys.argv[1]
    if action=='prepare':prepare()
    elif action=='freeze':freeze()
    elif action=='validate':
        for stage in ('pilot','test'):print(stage,len(load_plan(stage)['cells']))
    else:raise SystemExit('prepare / freeze / validate required')
