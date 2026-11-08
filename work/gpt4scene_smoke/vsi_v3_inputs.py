"""VSI v3: filter the immutable v2 request plans and change only the model."""
from pathlib import Path
import json
import sys

import vsi_v2_inputs as old
import vsi_v3_select_available as selection

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results/vsi_v3'
LOCAL=OUT/'local_data/experiment'
CONDITIONS=('M_N_32','U_N_32','R_G32','T_0')
GEN=dict(model='qwen3.6-plus-2026-04-02',temperature=0,top_p=1,max_tokens=256,enable_thinking=False)
PRICE=dict(input_cny_per_million=2,output_cny_per_million=12,input_tier_max=256000)
read,sha,canonical_sha=old.read,old.sha,old.canonical_sha
prompt,images_for=old.prompt,old.images_for


def save(path,value):
    selection.immutable(Path(path),value)


def carry():
    return read(OUT/'model_selection_round2/budget_ledger.json')


def convert(cell):
    if cell['config'] not in CONDITIONS or 'ground_truth' in cell:raise ValueError('Invalid v3 cell')
    c={k:v for k,v in cell.items() if k!='cell_sha256'}
    c['generation']=dict(GEN)
    # Same conservative input bound as v2, priced at this model's list price.
    c['reserved_cost_microcny']=(250*len(c['images'])+len(c['prompt'].encode())+128)*2+256*12
    c['cell_sha256']=canonical_sha(c)
    return c


def freeze():
    selected=read(OUT/'model_selection_round2.json')
    if selected['selected']!=GEN['model'] or not all(v['passed'] for v in selected['outcomes'][-1]['checks'].values()):
        raise ValueError('Selected model does not satisfy the four gates')
    selection.load_plan()
    plans={stage:old.load_plan(stage) for stage in ('pilot','test')}
    if [plans[x]['question_count'] for x in ('pilot','test')]!=[10,570]:raise ValueError('V2 question count changed')
    questions=read(old.LOCAL/'questions.json')
    if any('ground_truth' in r for rows in questions.values() for r in rows):raise ValueError('Reference in input projection')
    save(LOCAL/'questions.json',questions)
    save(OUT/'selection.json',read(old.OUT/'selection.json'))
    save(OUT/'input_manifest.json',dict(source=str(old.OUT/'input_manifest.json'),source_sha256=sha(old.OUT/'input_manifest.json'),
        conditions=list(CONDITIONS),images=plans['test']['images'],image_transform='none; exact v2 files and ordering'))
    manifest=read(old.OUT/'analysis_manifest.json')
    analysis_sources=dict(manifest['sources'])
    for p in [ROOT/'vsi_v3_analysis.py',ROOT/'test_vsi_v3_experiment.py',old.OUT/'paired_scores.json']:
        analysis_sources[str(p)]=sha(p)
    save(OUT/'analysis_manifest.json',dict(sources=analysis_sources,bootstrap=1000,permutations=10000,seed=0,
        primary=['H1','H2'],cross_model='paired difference of M_N_32 minus R_G32 effects; descriptive CI, no p value',
        reference_access='Only after all 2280 formal cells are terminal and all attempt starts have results.'))
    files=list(ROOT.glob('vsi_v3*.py'))+list(ROOT.glob('test_vsi_v3*.py'))
    files += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','selection.json','input_manifest.json',
        'analysis_manifest.json','model_selection_round2.json','MODEL_SELECTION_ROUND2_PROTOCOL.json')]
    files += [OUT/'model_selection_round2/budget_ledger.json',LOCAL/'questions.json']
    for folder in ('model_check','model_selection','model_selection_round2'):
        for sub in ('attempt_starts','attempts','responses'):
            files += list((OUT/folder/sub).glob('*.json'))
    sources={str(p):sha(p) for p in files}
    ledger=carry();exposure=round(ledger['total_exposure_cny']*1e6)
    if exposure>=30_000_000:raise ValueError('Prior probes exhaust budget')
    for stage,original in plans.items():
        original_sources=dict(original['sources'])
        for p in (old.OUT/f'{stage}_request_plan.json',old.OUT/f'{stage}_request_plan.sha256.json',old.LOCAL/f'{stage}_request_plan.json'):
            original_sources[str(p)]=sha(p)
        cells=[convert(c) for c in original['cells'] if c['config'] in CONDITIONS]
        plan=dict(stage=stage,endpoint=original['endpoint'],sources=dict(original_sources,**sources),images=original['images'],
            cells=cells,conditions=list(CONDITIONS),question_count=original['question_count'],budget_cny=30,
            prior_exposure_microcny=exposure,prior_known_cost_microcny=round(ledger['known_usage_cost_cny']*1e6),
            prior_unknown_microcny=round((ledger['prior_unknown_reserve_cny']+ledger['new_unknown_reserve_cny'])*1e6),
            prior_attempts=ledger['prior_attempts']+ledger['new_attempts'],prices=PRICE)
        private=LOCAL/f'{stage}_request_plan.json';save(private,plan)
        save(OUT/f'{stage}_request_plan.json',dict(plan,cells=[{k:v for k,v in c.items() if k!='prompt'} for c in cells],private_plan=str(private),private_plan_sha256=sha(private)))
        save(OUT/f'{stage}_request_plan.sha256.json',dict(sha256=sha(OUT/f'{stage}_request_plan.json')))


def load_plan(stage,verify_images=True):
    if stage not in ('pilot','test'):raise ValueError('Invalid stage')
    public=OUT/f'{stage}_request_plan.json'
    if sha(public)!=read(public.with_suffix('.sha256.json'))['sha256']:raise ValueError('Public plan changed')
    pub=read(public)
    if sha(pub['private_plan'])!=pub['private_plan_sha256']:raise ValueError('Private plan changed')
    plan=read(pub['private_plan'])
    for p,digest in plan['sources'].items():
        if sha(p)!=digest:raise ValueError('Frozen source changed: '+p)
    if verify_images:
        for p,digest in plan['images'].items():
            if sha(p)!=digest:raise ValueError('Frozen image changed: '+p)
    old_cells={c['cell_id']:c for c in read(old.LOCAL/f'{stage}_request_plan.json')['cells']}
    for n,c in enumerate(plan['cells']):
        if c['config']!=CONDITIONS[n%4] or len(c['images'])!=(0 if c['config']=='T_0' else 32):raise ValueError('Condition order changed')
        if c!=convert(old_cells[c['cell_id']]):raise ValueError('V3 prompt/images differ from v2 or generation changed')
    if len(plan['cells'])!=plan['question_count']*4:raise ValueError('Missing cells')
    return plan


if __name__=='__main__':
    if sys.argv[1]=='freeze':freeze();print('V3 plans frozen: 40 pilot + 2280 formal; no API calls.')
    elif sys.argv[1]=='validate':
        for stage in ('pilot','test'):print(stage,len(load_plan(stage)['cells']))
    else:raise SystemExit('freeze or validate required')
