"""Freeze answer-free development requests, run the pricing pilot and apply its gates."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import importlib.util
import math
from pathlib import Path
import random
import signal
from statistics import mean
import subprocess
import sys

from PIL import Image
import routed_confirm_kimi_v1 as k
import routed_confirm_v1 as router
import vsi_objlist_v1_inputs as lists
from vsi_v1_runtime import FrozenGuard


ROOT, OUT = k.ROOT, k.OUT
LOCAL = OUT/'local_data'
PRIVATE = LOCAL/'runtime'
spec = importlib.util.spec_from_file_location('_kimi_router_checkpoint', ROOT/'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.OUT = PRIVATE
engine.INPUT_UPPER = 229376
active_client = None


def usage_micro(usage):
    value = k.money(usage)
    return None if value is None else math.ceil(value*1e6-1e-8)


engine.known_usage_microcny = usage_micro


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def method_guard():
    source=ROOT/'results/routed_confirm_v1/freeze.json'
    k.frozen_blob(source)
    frozen=k.read(source)
    names=['routed_confirm_v1.py','metric_tool_check_v2.py','metric_tool_check_v1.py','offline_fusion_v1.py',
           'objlist_v1.py','vsi_objlist_v1_inputs.py','spatial_scoring.py','run.py','vsi_v1_scoring.py']
    models={n:frozen['sources'][str(ROOT/n)] for n in names}
    k.require(all(k.sha(ROOT/n)==h for n,h in models.items()),'Frozen v1 router code differs')
    k.require(digest(lists.HEADER_R)==frozen['version_b_header_sha256'] and
              engine.canonical_sha(router.metric.SYNONYMS)==frozen['synonyms_sha256'],'Router header or synonyms differ')
    return dict(original_freeze_sha256=k.sha(source),sources=models,synonyms_sha256=frozen['synonyms_sha256'],
                header_b_sha256=frozen['version_b_header_sha256'])


def choose_pilot(rows):
    rng=random.Random(0)
    rooms=rng.sample(sorted(q['id'] for q in rows if q['question_type']==router.ROOM),2)
    sizes=rng.sample(sorted(q['id'] for q in rows if q['question_type']==router.SIZE),8)
    return [(n,'R') for n in rooms+sizes[:4]]+[(n,'RL') for n in sizes[4:]]


def make_cell(q,baseline,arm,objects,stage,dimension_cache):
    prompt=k.development.prompt(q) if arm=='R' else router.list_prompt(q,objects)
    paths,hashes=baseline['images'],baseline['image_sha256']
    k.require(len(paths)==len(hashes)==32 and baseline['scene_id']==q['scene_name'],'Invalid original frame sequence')
    visual_bound=0
    for path,expected in zip(paths,hashes,strict=True):
        if path not in dimension_cache:
            k.require(k.sha(path)==expected,'Frame differs')
            with Image.open(path) as im:
                w,h=im.size
            k.require((w,h)==(512,384),'Unexpected original video frame dimensions')
            dimension_cache[path]=(expected,math.ceil(w/14)*math.ceil(h/14)+8)
        k.require(dimension_cache[path][0]==expected,'Conflicting image hash')
        visual_bound+=dimension_cache[path][1]
    input_bound=visual_bound+len(prompt.encode())+512
    c=dict(cell_id=f'{stage}_kimi_{arm}_{q["scene_name"]}_{q["id"]}',stage=stage,phase=stage,
           config='kimi_'+arm,model_key='kimi',arm=arm,qid=q['id'],scene_id=q['scene_name'],
           question_type=q['question_type'],prompt=prompt,prompt_sha256=digest(prompt),images=paths,
           image_sha256=hashes,generation=dict(k.GENERATE),reserved_cost_microcny=4*input_bound+256*21)
    c['cell_sha256']=engine.canonical_sha(c)
    return c


def prepare():
    k.verify_plan()
    gate=k.read(OUT/'MODEL_CHECK.json')
    k.require(gate['passed'] and gate['returned_model']==k.GENERATE['model'],'Model eligibility failed')
    methods=method_guard()
    files=[k.DEV/'test_request_plan.json',lists.OUT/'test_request_plan.json']
    for path in files:
        rec=path.with_suffix('.sha256.json');k.frozen_blob(rec)
        k.require(k.sha(path)==k.read(rec)['sha256'],'Historical development plan changed')
    prior=k.read(files[0])
    by_id={c['qid']:c for c in prior['cells'] if c['config']=='R_G32'}
    hist={c['qid']:c for c in k.read(files[1])['cells'] if c['model_key']=='q36' and c['arm']=='RL'}
    qfile=k.DEV/'local_data/questions.json'
    k.require(k.sha(qfile)==k.read(k.DEV/'selection.json')['answer_free_questions_sha256'],'Development questions differ')
    all_q=k.read(qfile)['test']
    k.reject_references(all_q)
    qs=sorted([q for q in all_q if q['question_type'] in (router.ROOM,router.SIZE)],key=lambda q:q['id'])
    k.require(len(all_q)==570 and Counter(q['question_type'] for q in qs)=={router.ROOM:14,router.SIZE:108},
              'Wrong calibration sample')
    obj=lists.OUT/'object_lists.json'
    k.frozen_blob(lists.OUT/'object_lists.sha256')
    k.require(k.sha(obj)==(lists.OUT/'object_lists.sha256').read_text().split()[0],'Dev objects differ')
    objects=k.read(obj)['lists']
    cells=[];cache={}
    for q in qs:
        n=q['id'];base=by_id[n]
        k.require(router.template(q['question'])==q['question_type'],'Template mismatch')
        for arm in (('R','RL') if q['question_type']==router.SIZE else ('R',)):
            c=make_cell(q,base,arm,objects[q['scene_name']],'development',cache)
            old=base if arm=='R' else hist[n]
            k.require(all(c[f]==old[f] for f in ('prompt_sha256','images','image_sha256')),
                      'Historical baseline or version-b list prompt differs')
            cells.append(c)
    keys=choose_pilot(qs);ids={(c['qid'],c['arm']):c['cell_id'] for c in cells}
    pilot=[ids[key] for key in keys]
    k.require(len(ids)==len(cells)==230 and len(set(n for n,_ in keys))==10,'Duplicate or missing dev cell')
    paths=[Path(__file__).resolve(),ROOT/'test_routed_confirm_kimi_v1_development.py',OUT/'MODEL_CHECK.json',
           OUT/'attempt.json',OUT/'probe_plan.json',OUT/'CALIBRATION_PLAN.md',obj,qfile,*files]
    sources={str(p):k.sha(p) for p in paths}
    sources.update({str(ROOT/name):h for name,h in methods['sources'].items()})
    plan=dict(cells=cells,pilot=pilot,endpoint=prior['endpoint'],sources=sources,
              methods=methods,probe_cost=gate['budget'],dimensions=[512,384])
    k.put(LOCAL/'development_plan.json',plan)
    public=[{key:c[key] for key in ('cell_id','cell_sha256','qid','arm','scene_id','question_type','prompt_sha256',
                                      'image_sha256','reserved_cost_microcny')} for c in cells]
    k.put(OUT/'development_plan.json',dict(cells=public,pilot=pilot,methods=methods,sources=sources,
          private_plan_sha256=k.sha(LOCAL/'development_plan.json'),workers=2,timeout=[20,180],attempts_per_cell=4,
          reservation='4 micro-CNY per bounded input token and 21 per maximum output token. '
          'Input allowance for each 512x384 image is the unmerged 14-pixel patch grid plus eight framing tokens, '
          'plus full prompt UTF-8 bytes and 512 message tokens. Probe observed 268 image tokens/image. '
          'This allowance is only for budgeting; the actual request has the original 32 images.',
          references_accessed=False))
    k.put(OUT/'development_plan.sha256',(k.sha(OUT/'development_plan.json')+'  development_plan.json\n').encode())


def load():
    k.verify_plan()
    public=OUT/'development_plan.json'
    k.require(k.sha(public)==(OUT/'development_plan.sha256').read_text().split()[0],'Dev freeze differs')
    p=LOCAL/'development_plan.json'
    k.require(k.sha(p)==k.read(public)['private_plan_sha256'],'Private development freeze differs')
    plan=k.read(p); guard=FrozenGuard(plan['sources'])
    guard.verify()
    return plan,guard


class Client(engine.Client):
    def __init__(self,endpoint,key,guard):
        super().__init__(endpoint,key)
        self.guard=guard

    def admit(self,cell,number,request_file):
        self.guard.verify(zip(cell['images'],cell['image_sha256'],strict=True))
        return super().admit(cell,number,request_file)

    def settle(self,cell,number,record):
        if record.get('http_status') in (401,403):
            self.halt('api_access_denied')
        if record['status']=='ok':
            body=record['response_json']
            if body.get('model')!=k.GENERATE['model'] or k.reasoning_evidence(body):
                self.halt('model_or_reasoning_changed')
            cost=usage_micro(record.get('usage'))
            if cost is not None and cost>cell['reserved_cost_microcny']:
                self.halt('observed_usage_above_reserve')
        super().settle(cell,number,record)


def export():
    """Publish receipts and hashes, keeping prompts and JPEGs in the local data tree."""
    for sub in ('attempt_starts','attempts','responses'):
        for p in (PRIVATE/sub).glob('*.json'):
            out=OUT/'runtime'/sub/p.name
            if out.exists():continue
            row=k.read(p)
            if sub=='responses':
                row={a:b for a,b in row.items() if a!='prompt'}
                row['private_response_sha256']=k.sha(p)
            k.put(out,row)
    for name in ('budget_ledger.json','checkpoint.json','budget_stop.json'):
        p=PRIVATE/name
        if p.exists():k.put(OUT/'runtime'/name,p.read_bytes(),mutable=True)


def totals(plan):
    probe=plan['probe_cost']
    records=[k.read(p) for p in sorted((PRIVATE/'attempts').glob('*.json'))]
    starts={p.name for p in (PRIVATE/'attempt_starts').glob('*.json')}
    finished={p.name for p in (PRIVATE/'attempts').glob('*.json')}
    k.require(starts==finished,'Unsettled attempts; costs remain reserved')
    known=probe['known_usage_cny']+sum(k.money(x.get('usage')) or 0 for x in records)
    unknown=probe['unknown_or_inflight_reserve_cny']+sum(x['uncertain_reserve_microcny'] for x in records)/1e6
    b=k.read(PRIVATE/'budget_ledger.json')
    # The dispatch engine rounds known charges up to whole micro-yuan per attempt.
    k.require(b['inflight_attempts']==0 and b['attempts_started']==len(records) and
              abs(b['budget_exposure_cny']+probe['exposure_cny']-known-unknown)<(len(records)+1)*.0000011 and
              known+unknown<=30,'Budget did not reconcile')
    return dict(known_cny=round(known,8),unknown_reserve_cny=round(unknown,8),exposure_cny=round(known+unknown,8),
                budget_cny=30,attempts=1+len(records),automatic_retries=sum(x['attempt']>1 for x in records),
                known_input_tokens=sum((x.get('usage') or {}).get('prompt_tokens',0) for x in records),
                known_output_tokens=sum((x.get('usage') or {}).get('completion_tokens',0) for x in records))


def evaluate_pilot(cells,records,expense):
    received=bad=0;invalid=[];lost=[];arms={}
    for c in cells:
        r=records[c['cell_id']]
        if r['status']=='transport_failure':
            lost.append(c['cell_id']);continue
        k.require(r['status']=='ok','Pilot not terminal')
        received+=1
        if official_parse(r,c) is None or r.get('finish_reason')=='length':
            bad+=1;invalid.append(c['cell_id'])
        u=r.get('usage');value=k.money(u)
        if value is not None:
            arms.setdefault(c['arm'],[]).append((value,u))
    grouped={}
    counts=Counter(c['arm'] for c in cells)
    for arm in ('R','RL'):
        rows=arms.get(arm,[])
        grouped[arm]=dict(pilot_cells=counts[arm],with_usage=len(rows),mean_cost_cny=mean(v for v,_ in rows) if rows else None,
                          mean_input_tokens=mean(u['prompt_tokens'] for _,u in rows) if rows else None,
                          mean_output_tokens=mean(u['completion_tokens'] for _,u in rows) if rows else None)
    rprice,lprice=[grouped[a]['mean_cost_cny'] for a in ('R','RL')]
    remaining={'R':122-counts['R'],'RL':108-counts['RL']}
    off=on=None
    if rprice is not None and lprice is not None:
        off=expense['exposure_cny']+(remaining['R']+386)*rprice+remaining['RL']*lprice
        on=off+145*lprice
    ratio=bad/received if received else None
    failures=[]
    if ratio is None or ratio>.05:failures.append('parse_gate')
    if len(lost)>2:failures.append('terminal_transport_gate')
    if on is None or on>26:failures.append('price_gate')
    return dict(passed=not failures,stop_reasons=failures,received=received,invalid_or_truncated=bad,parse_failure_rate=ratio,
                invalid_cells=invalid,terminal_transport_failures=len(lost),terminal_transport_cells=lost,arms=grouped,
                remaining_calibration_cells=remaining,holdout_baselines=386,holdout_lists_if_enabled=145,
                total_cny_if_lists_disabled=off,total_cny_if_lists_enabled=on,price_threshold_cny=26,
                parse_stop_above=.05,transport_stop_above=2,expenses=expense)


def official_parse(record,cell):
    return k.official.parsed_answer(record.get('answer') or '',cell['question_type'])


def run(phase):
    global active_client
    plan,guard=load()
    all_cells=plan['cells'];lookup={c['cell_id']:c for c in all_cells}
    k.require(len(lookup)==len(all_cells),'Duplicate cells')
    selected=[lookup[n] for n in plan['pilot']] if phase=='pricing' else all_cells
    if phase!='pricing':
        k.require(k.read(OUT/'PILOT.json')['passed'],'Pricing pilot stopped')
    carry=math.ceil(plan['probe_cost']['exposure_cny']*1e6-1e-8)
    engine.BUDGET_MICROCNY=k.CAP_MICRO-carry
    endpoint,key=k.credentials.config();k.require(endpoint==plan['endpoint'],'Changed Beijing endpoint')
    with engine.runner_lock():
        unsafe=[c['cell_id'] for c in all_cells if engine.state(c) in ('unknown_dispatch','invalid_attempt_log','invalid_response_log')]
        if unsafe:
            k.put(OUT/'runtime'/'unsettled.json',dict(cells=unsafe,remaining_reserved=True))
            export()
            raise RuntimeError('Unsettled attempts; no duplicate dispatch')
        client=Client(endpoint,key,guard);active_client=client
        remaining=[c for c in selected if engine.state(c) not in ('ok','transport_failure')]
        completed=len(selected)-len(remaining)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs={pool.submit(client.request,c):c for c in remaining}
                for job in as_completed(jobs):
                    state=job.result()
                    if state in ('ok','transport_failure'):
                        completed+=1
                        cp=dict(phase=phase,total=len(selected),completed=completed,last_cell=jobs[job]['cell_id'],
                                state=state,at=engine.now())
                        engine.write(PRIVATE/'checkpoint.json',cp,replace=True)
                        print(cp,flush=True)
            if client.reason:
                raise RuntimeError('Dispatch stopped: '+client.reason)
        finally:
            export()
        k.require(completed==len(selected),'Stage incomplete')
        records={c['cell_id']:k.read(PRIVATE/'responses'/(c['cell_id']+'.json')) for c in selected}
        if phase=='pricing':
            result=evaluate_pilot(selected,records,totals(plan))
            k.put(OUT/'PILOT.json',result)
            print('Pricing gate',result['passed'],result['stop_reasons'],flush=True)
        else:
            k.put(OUT/'CALIBRATION_CLOSED.json',dict(cells=len(selected),expenses=totals(plan),references_opened=False,
                  response_sha256={n:k.sha(PRIVATE/'responses'/(n+'.json')) for n in records}))


def launch(phase):
    plan,_=load()
    k.require(phase=='pricing' or k.read(OUT/'PILOT.json')['passed'],'Pricing gate stopped')
    done=OUT/('PILOT.json' if phase=='pricing' else 'CALIBRATION_CLOSED.json')
    if done.exists():
        print('Stage already closed');return
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    log=LOCAL/(phase+'_'+stamp+'.log')
    with log.open('xb') as f:
        child=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',str(Path(__file__).resolve()),
                                'run',phase],stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,
                               cwd=ROOT,start_new_session=True,close_fds=True)
    k.put(OUT/'run.pid',(str(child.pid)+'\n').encode(),mutable=True)
    print('PID',child.pid,'log',log)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','launch','run'))
    parser.add_argument('phase',choices=('pricing','calibration'),nargs='?',default='pricing')
    args=parser.parse_args()
    if args.action=='prepare':prepare()
    elif args.action=='launch':launch(args.phase)
    else:
        def stop(sig,frame):
            if active_client is not None:active_client.halt('signal_stop')
        signal.signal(signal.SIGTERM,stop)
        signal.signal(signal.SIGINT,stop)
        run(args.phase)
