"""Second ordered selection: 32-image accounting, parse, no thinking, fixed sampling.

One request per candidate; no scoring or reference access. All old attempt bytes
and frozen source files are preserved. No benchmark request is sent here.
"""
import argparse
import importlib.util
import json
from pathlib import Path

from PIL import Image
import vsi_v3_model_check as prior
import vsi_v1_scoring as scoring

ROOT, OUT = prior.ROOT, prior.OUT
PRIVATE = OUT/'local_data/model_selection_round2'
PUBLIC = OUT/'model_selection_round2'
CANDIDATES = ('qwen3.6-plus-2026-04-02','kimi-k2.5',
              'qwen3.5-plus-2026-04-20','qwen3.5-397b-a17b')
spec=importlib.util.spec_from_file_location('_vsi_v3_round2_selector',ROOT/'vsi_v3_select_model.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.PRIVATE,base.PUBLIC=PRIVATE,PUBLIC
engine=base.engine;engine.OUT=PRIVATE
read,sha,immutable=prior.read,prior.sha,prior.immutable
PRICES={'qwen3.6-plus-2026-04-02':dict(input_cny_per_million=2,output_cny_per_million=12,
                                    max_input_tokens=256_000)}


def known_cost(model,usage):
    if model not in PRICES or not isinstance(usage,dict):return None
    a,b=usage.get('prompt_tokens'),usage.get('completion_tokens')
    if any(not isinstance(x,int) or isinstance(x,bool) or x<0 for x in (a,b)):return None
    rates=PRICES[model]
    if a>rates['max_input_tokens']:return None
    return a*rates['input_cny_per_million']+b*rates['output_cny_per_million']


def settlement(record,reserve):
    known=known_cost(record.get('requested_model'),record.get('usage'))
    if known is None:return 0,reserve
    return (known,0) if record['status']=='ok' else (known,max(0,reserve-known))


engine.settlement=settlement


def generation(model):
    # The current Alibaba Kimi documentation uses enable_thinking, not the native
    # Moonshot endpoint's different thinking object. Do not change endpoints.
    return dict(model=model,temperature=0,top_p=1,max_tokens=256,enable_thinking=False)


def image_expectation(images,model):
    dims=[]
    for path in images:
        with Image.open(path) as image:dims.append(image.size)
    if len(dims)!=32 or any(x!=(512,384) for x in dims):
        raise ValueError('Same pilot 32-image dimensions changed')
    if model.startswith('qwen'):
        return dict(image_count=32,dimensions=dims,tokens_per_image=194,expected_image_tokens=6208,
                    formula='512*384/(32*32)+2, summed over 32 images')
    return dict(image_count=32,dimensions=dims,expected_image_tokens=None,
                formula='No verified Kimi formula; require returned per-image accounting for 32 images')


def freeze():
    previous,_=prior.load_plan();original=previous['cells'][0]
    catalog=read(OUT/'available_models.json')['models']
    if not all(model in catalog for model in CANDIDATES):raise ValueError('Candidate absent from frozen catalog')
    question=next(r for r in read(prior.old_inputs.LOCAL/'questions.json')['pilot'] if r['id']==original['qid'])
    if 'ground_truth' in question:raise ValueError('Reference in question projection')
    ledger=read(OUT/'model_selection/budget_ledger.json')
    carry=round(ledger['total_exposure_cny']*1e6)
    if carry+4_000_000>30_000_000:raise ValueError('Not enough budget for four one-shot probes')
    sources=dict(previous['sources'])
    for path in (ROOT/'vsi_v3_select_available.py',ROOT/'test_vsi_v3_select_available.py',
                 ROOT/'vsi_v3_select_model.py',ROOT/'vsi_v1_scoring.py',OUT/'available_models.json',
                 OUT/'model_selection/budget_ledger.json',OUT/'MODEL_SELECTION_PLAN.json',
                 OUT/'MODEL_SELECTION_ROUND2_PROTOCOL.json'):
        sources[str(path)]=sha(path)
    cells=[]
    for n,model in enumerate(CANDIDATES,1):
        c={k:v for k,v in original.items() if k!='cell_sha256'}
        c.update(cell_id=f'select_round2_{n:02d}_{model}_{original["qid"]}',stage='selection_round2',phase='selection_round2',
                 candidate=model,priority=n,generation=generation(model),options=question['options'],
                 image_expectation=image_expectation(c['images'],model),reserved_cost_microcny=1_000_000)
        c['cell_sha256']=engine.canonical_sha(c);cells.append(c)
    plan=dict(created_at=engine.now(),sources=sources,cells=cells,endpoint=previous['endpoint'],
              original_pilot_cell=previous['original_pilot_cell'],budget_cny=30,prior_exposure_microcny=carry,
              prior_attempts=6,max_attempts_per_candidate=1,criteria=['a','b','c','d'],prices=PRICES,
              selection_uses_ground_truth=False,selection_uses_accuracy=False)
    immutable(PRIVATE/'plan.json',plan)
    immutable(OUT/'MODEL_SELECTION_ROUND2_PLAN.json',dict(plan,cells=[{k:v for k,v in c.items() if k not in ('prompt','options')} for c in cells],private_plan_sha256=sha(PRIVATE/'plan.json')))
    immutable(OUT/'MODEL_SELECTION_ROUND2_PLAN.sha256.json',dict(sha256=sha(OUT/'MODEL_SELECTION_ROUND2_PLAN.json')))


def load_plan():
    public=OUT/'MODEL_SELECTION_ROUND2_PLAN.json'
    if sha(public)!=read(public.with_suffix('.sha256.json'))['sha256']:raise ValueError('Public plan changed')
    if sha(PRIVATE/'plan.json')!=read(public)['private_plan_sha256']:raise ValueError('Private plan changed')
    plan=read(PRIVATE/'plan.json');guard=prior.old_runtime.FrozenGuard(plan['sources']);guard.verify()
    for c in plan['cells']:
        guard.verify(zip(c['images'],c['image_sha256'],strict=True))
        if engine.canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'})!=c['cell_sha256']:raise ValueError('Cell changed')
    return plan,guard


class Client(base.OneRequestClient):
    def settle(self,cell,number,record):
        record['requested_model']=cell['generation']['model']
        super().settle(cell,number,record)


def reasoning_evidence(value,path='response'):
    found=[]
    if isinstance(value,dict):
        for key,item in value.items():
            loc=path+'.'+key
            if key in ('reasoning_content','reasoning','thinking','reasoning_tokens','thinking_tokens') and item not in (None,'',0,[],{}):
                found.append(loc)
            found+=reasoning_evidence(item,loc)
    elif isinstance(value,list):
        for n,item in enumerate(value):found+=reasoning_evidence(item,f'{path}[{n}]')
    elif isinstance(value,str) and any(t in value.lower() for t in ('<think>','</think>','<thinking>')):
        found.append(path+'[thinking_tag]')
    return sorted(set(found))


def outcome(cell,attempt):
    result=base.outcome(cell,attempt)
    body=attempt.get('response_json') or {};usage=attempt.get('usage') or {}
    if not isinstance(body,dict):body={}
    ok=attempt.get('http_status')==200 and attempt.get('status')=='ok' and not body.get('error')
    expected=cell['image_expectation']['expected_image_tokens'];prompt=usage.get('prompt_tokens')
    details=usage.get('prompt_tokens_details') or {}
    images=details.get('image_tokens',usage.get('image_tokens'))
    if expected is not None:
        total_matches=isinstance(prompt,int) and expected<=prompt<=expected+len(cell['prompt'].encode())+128
        image_matches=images==expected if images is not None else total_matches
        verified=total_matches and image_matches
    else:
        per_image=details.get('images')
        verified=(isinstance(per_image,list) and len(per_image)==32 and isinstance(prompt,int)
                  and all(isinstance(v,dict) and isinstance(v.get('tokens'),int) and v['tokens']>0 for v in per_image)
                  and sum(v['tokens'] for v in per_image)<=prompt)
    reasoning=reasoning_evidence(body)
    complete=attempt.get('finish_reason')=='stop'
    result['checks']={
        'a':dict(passed=bool(ok and complete and verified),http_ok=bool(ok),request_images=32,
                 finish_reason=attempt.get('finish_reason'),expected_image_tokens=expected,
                 returned_image_tokens=images,prompt_tokens=prompt,tokens_consistent=bool(verified),
                 evidence='Frozen image bytes and count; official Qwen image-token formula plus usage; no extra request.'),
        'b':dict(passed=bool(ok and result['parsed_answer'] is not None),parsed_answer=result['parsed_answer'],scored=False),
        'c':dict(passed=bool(ok and not reasoning and cell['generation']['enable_thinking'] is False),
                 enable_thinking_sent=False,nonempty_reasoning_fields=reasoning),
        'd':dict(passed=bool(ok and cell['generation']['temperature']==0 and cell['generation']['top_p']==1),
                 temperature_sent=0,top_p_sent=1,evidence='Unmodified requested parameters; API acceptance and documented supported ranges. No backend sampling echo exists.')}
    result['passed']=all(v['passed'] for v in result['checks'].values())
    return result


def export(plan):
    for folder in ('attempt_starts','attempts'):
        for path in (PRIVATE/folder).glob('*.json'):immutable(PUBLIC/folder/path.name,read(path))
    for path in (PRIVATE/'responses').glob('*.json'):
        row={k:v for k,v in read(path).items() if k not in ('prompt','options')}
        immutable(PUBLIC/'responses'/path.name,dict(row,private_response_sha256=sha(path)))
    if (PRIVATE/'budget_ledger.json').exists():
        budget=read(PRIVATE/'budget_ledger.json');prior_cost=plan['prior_exposure_microcny']/1e6
        total=dict(updated_at=budget['updated_at'],budget_cny=30,prior_attempts=6,new_attempts=budget['attempts_started'],
                   known_usage_cost_cny=budget['known_settled_cny'],prior_unknown_reserve_cny=prior_cost,
                   new_unknown_reserve_cny=budget['uncertain_reserve_cny'],
                   total_exposure_cny=prior_cost+budget['budget_exposure_cny'],inflight_attempts=budget['inflight_attempts'],
                   prices=PRICES,price_note='Full official Beijing list price; no cache or free-quota discount assumed.')
        PUBLIC.mkdir(exist_ok=True);(PUBLIC/'budget_ledger.json').write_text(json.dumps(total,ensure_ascii=False,indent=2)+'\n')


def run():
    with engine.runner_lock():
        plan,guard=load_plan();engine.BUDGET_MICROCNY=30_000_000-plan['prior_exposure_microcny']
        endpoint,key=prior.old_runtime.config()
        if endpoint!=plan['endpoint']:raise ValueError('Endpoint changed')
        results=[]
        for cell in plan['cells']:
            file=PUBLIC/'outcomes'/f'{cell["priority"]:02d}.json'
            if file.exists():row=read(file)
            else:
                client=Client(endpoint,key,guard)
                try:client.request(cell)
                finally:export(plan)
                _,ap=engine.attempt_paths(cell['cell_id'],1)
                if not ap.exists():raise RuntimeError('Unsettled prior dispatch; do not resend')
                row=outcome(cell,read(ap));immutable(file,row)
            results.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
            if row['passed']:break
        selected=results[-1]['requested_model'] if results[-1]['passed'] else None
        immutable(OUT/'model_selection_round2.json',dict(at=engine.now(),selected=selected,outcomes=results,
            criteria_only=True,scored_questions=0,ground_truth_read=False,formal_requests=0,
            stopped_after_first_eligible_model=selected is not None))
        print(json.dumps(dict(selected=selected,attempted=len(results))),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('freeze','validate','run'));a=p.parse_args()
    if a.action=='freeze':freeze();print('Round2 frozen, no requests.')
    elif a.action=='validate':load_plan();print('Round2 source and image SHA256 verified, no requests.')
    else:run()
