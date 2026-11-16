"""Freeze, run and checkpoint the amended Kimi requests without accessing reference answers."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import importlib.util
import math
from pathlib import Path
import re
import signal
import subprocess
import sys
from types import SimpleNamespace

import requests

import routed_confirm_kimi_v1 as k
import routed_confirm_kimi_v1_development as old
from vsi_v1_runtime import FrozenGuard

ROOT, OUT = k.ROOT, k.OUT
AM = OUT / 'amended'
LOCAL = OUT / 'local_data/amended'
PRIVATE = LOCAL / 'runtime'
PUBLIC = AM / 'runtime'
PRIOR_COMMIT = 'd16bf4389bb661b50b2d2853013ed2623fb2a81a'
SUFFIX = 'Answer with a single number only. Do not include units, ranges, or any explanation.'
CAP = 42_000_000
require, read, put, sha = k.require, k.read, k.put, k.sha
NUM = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
RANGE = re.compile(r'^' + NUM + r'\s*(?:[-–—~～至]|to\b|through\b)\s*' + NUM, re.IGNORECASE)
spec = importlib.util.spec_from_file_location('_routed_kimi_amended_transport', ROOT/'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.OUT = PRIVATE
engine.INPUT_UPPER = 229376
engine.known_usage_microcny = old.usage_micro
active = None


def stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')


def committed(path, revision):
    name = str(path.relative_to(ROOT))
    expected = subprocess.check_output(['git','rev-parse',f'{revision}:./{name}'],cwd=ROOT)
    actual = subprocess.check_output(['git','hash-object',str(path)],cwd=ROOT)
    require(actual == expected, f'{name} differs from {revision}')


def sidecar(path):
    put(path.with_suffix('.sha256'), (sha(path)+'  '+path.name+'\n').encode())


def verify_sidecar(path):
    require(path.with_suffix('.sha256').read_text().split()==[sha(path),path.name], 'Hash differs: '+path.name)


def parsed(answer, task, *, original=False):
    raw = answer or ''
    if original:
        return k.official.parsed_answer(raw,task)
    raw = raw.strip()
    if RANGE.match(raw):
        return None
    first = raw.split(maxsplit=1)
    return k.official.parsed_answer(first[0] if first else '',task)


def amend_cell(source, phase, *, group=None):
    require(old.digest(source['prompt'])==source['prompt_sha256'] and SUFFIX not in source['prompt'], 'Invalid original prompt')
    require(len(source['images'])==len(source['image_sha256'])==32, 'Expected 32 ordered frames')
    prompt = source['prompt']+'\n'+SUFFIX
    cell = dict(source, cell_id='am1_'+source['cell_id'], stage=phase, phase=phase, prompt=prompt,
                original_prompt_sha256=source['prompt_sha256'], prompt_sha256=old.digest(prompt),
                reserved_cost_microcny=source['reserved_cost_microcny']+4*len(('\n'+SUFFIX).encode()))
    if group is not None:
        cell['group']=group
    cell.pop('cell_sha256')
    cell['cell_sha256']=engine.canonical_sha(cell)
    return cell


def prior_checks():
    files = [OUT/n for n in ('CALIBRATION_PLAN.md','CALIBRATION_PLAN.sha256','PRICING_SEAL.json',
             'PRICING_COSTS.json','PILOT.json','development_plan.json','development_plan.sha256')]
    for path in files:
        committed(path,PRIOR_COMMIT)
    sealed = read(OUT/'PRICING_SEAL.json')
    require(not sealed['reference_answers_accessed'] and sealed['holdout_requests']==0, 'Unexpected original stage')
    require(all(sha(OUT/p)==h for p,h in sealed['files'].items()),'Original attempt or response differs')
    costs = read(OUT/'PRICING_COSTS.json')
    require((costs['known_cny'],costs['unknown_reserve_cny'])==(.447228,1.418756),'Prior cost differs')
    return costs, files


def save_plan(kind, cells, pilot, endpoint, sources, metadata):
    require(len({c['cell_id'] for c in cells})==len(cells),'Duplicate cell')
    private=LOCAL/(kind+'_plan.json')
    put(private,dict(cells=cells,pilot=pilot,endpoint=endpoint))
    public=AM/(kind+'_plan.json')
    keys=('cell_id','cell_sha256','qid','question_type','scene_id','group','arm','original_prompt_sha256',
          'prompt_sha256','image_sha256','generation','reserved_cost_microcny')
    put(public,dict(private_sha256=sha(private),sources=sources,metadata=metadata,pilot=pilot,
                    cells=[{key:c[key] for key in keys if key in c} for c in cells]))
    sidecar(public)


def freeze_development():
    previous, files=prior_checks()
    original, _=old.load()
    require(not (OUT/'PREREGISTRATION.md').exists() or (AM/'development_plan.json').exists(),'Unexpected formal registration')
    cells=[amend_cell(c,'development') for c in original['cells']]
    pilot=['am1_'+n for n in original['pilot']]
    counts=Counter((c['question_type'],c['arm']) for c in cells)
    require(counts=={(old.router.ROOM,'R'):14,(old.router.SIZE,'R'):108,(old.router.SIZE,'RL'):108},'Wrong calibration cells')
    require(len(pilot)==10 and set(pilot)<={c['cell_id'] for c in cells}, 'Wrong revised pilot')
    for n in ('README.md','TESTS.json'):
        initial=subprocess.check_output(['git','show',f'{PRIOR_COMMIT}:./results/routed_confirm_kimi_v1/{n}'],cwd=ROOT)
        put(AM/'original_stop'/n,initial)
    sources=dict(original['sources'])
    for path in [*files,OUT/'AMENDMENT.md',Path(__file__).resolve(),ROOT/'test_routed_confirm_kimi_v1_revised.py',
                 ROOT/'analysis_v2_experiment.py',ROOT/'vsi_v1_runtime.py',ROOT/'routed_confirm_kimi_v1.py']:
        sources[str(path)]=sha(path)
    save_plan('development',cells,pilot,original['endpoint'],sources,dict(methods=old.method_guard(),
              carry=previous,read_timeout_seconds=300,connect_timeout_seconds=20,max_concurrent=2,
              max_attempts_per_cell=4,hard_cap_cny=42,price_gate_cny=38,old_pilot_reused_for_calibration=0,
              calibration_reference_reads=0,holdout_requests=0))


def load(kind, published=True):
    path=AM/(kind+'_plan.json')
    verify_sidecar(path)
    if published:
        for frozen in (path,path.with_suffix('.sha256'), OUT/'AMENDMENT.md'):
            committed(frozen,'HEAD')
            committed(frozen,'origin/main')
        if kind=='formal':
            for frozen in (OUT/'PREREGISTRATION.md',OUT/'PREREGISTRATION.sha256',OUT/'CALIBRATION.md',OUT/'CALIBRATION.sha256'):
                committed(frozen,'HEAD')
                committed(frozen,'origin/main')
    manifest=read(path); private=LOCAL/(kind+'_plan.json')
    require(sha(private)==manifest['private_sha256'],'Private plan differs')
    guard=FrozenGuard({**manifest['sources'],str(path):sha(path),str(private):sha(private)})
    guard.verify()
    return read(private),guard


class Session300(requests.Session):
    def post(self, url, **kwargs):
        require(kwargs.get('timeout')==(20,180),'Unexpected upstream timeout')
        kwargs['timeout']=(20,300)
        return super().post(url,**kwargs)


engine.requests = SimpleNamespace(Session=Session300,RequestException=requests.RequestException)


def configure_budget(carry):
    engine.BUDGET_MICROCNY=CAP-math.ceil(carry['exposure_cny']*1e6-1e-8)
    original_write=k.transport.write
    def write_data(path,value,replace=False):
        if path==PRIVATE/'budget_stop.json':
            value=dict(value,budget_cny=42,prior_exposure_cny=carry['exposure_cny'],
                       total_exposure_cny=value['budget_exposure_cny']+carry['exposure_cny'])
        original_write(path,value,replace=replace)
    engine.write=write_data


class Client(engine.Client):
    def __init__(self,endpoint,key,guard,carry):
        super().__init__(endpoint,key)
        self.guard,self.carry=guard,carry

    def admit(self,cell,number,request_file):
        self.guard.verify(zip(cell['images'],cell['image_sha256'],strict=True))
        return super().admit(cell,number,request_file)

    def settle(self,cell,number,record):
        super().settle(cell,number,record)
        if record.get('http_status') in (401,403):
            self.halt('account_blocked')
        if record['status']=='ok':
            body=record['response_json']
            if body.get('model')!=k.GENERATE['model'] or k.reasoning_evidence(body):
                self.halt('model_or_reasoning_changed')
            price=old.usage_micro(record.get('usage'))
            if price is not None and price>cell['reserved_cost_microcny']:
                self.halt('observed_usage_above_reserved_bound')

    def budget_snapshot(self):
        b=super().budget_snapshot()
        return dict(b,budget_cny=42,prior_exposure_cny=self.carry['exposure_cny'],
                    total_exposure_cny=round(b['budget_exposure_cny']+self.carry['exposure_cny'],8),
                    scope='amended attempts plus original exposure in total_exposure_cny')


def publish_cell(cell):
    name=cell['cell_id']
    for directory in ('attempt_starts','attempts','requests','responses'):
        files=((PRIVATE/directory).glob(name+'_*.json') if directory.startswith('attempt')
               else [PRIVATE/directory/(name+'.json')])
        for path in files:
            dest=PUBLIC/directory/path.name
            if not path.exists() or dest.exists():
                continue
            if directory.startswith('attempt'):
                put(dest,path.read_bytes())
            else:
                r=read(path)
                r={key:v for key,v in r.items() if key not in ('prompt','images','endpoint')}
                r['private_file_sha256']=sha(path)
                put(dest,r)


def costs():
    prior = read(OUT/'PRICING_COSTS.json')
    attempts=[read(p) for p in sorted((PRIVATE/'attempts').glob('*.json'))]
    starts={p.name for p in (PRIVATE/'attempt_starts').glob('*.json')}
    ends={p.name for p in (PRIVATE/'attempts').glob('*.json')}
    require(ends<=starts,'Result without start')
    current=math.fsum(k.money(a.get('usage')) or 0 for a in attempts)
    settled=sum(a['uncertain_reserve_microcny'] for a in attempts)/1e6
    active_reserve=sum(read(PRIVATE/'attempt_starts'/n)['original_reserve_microcny'] for n in starts-ends)/1e6
    known=prior['known_cny']+current
    unknown=prior['unknown_reserve_cny']+settled+active_reserve
    require(known+unknown<=42.000000001,'Hard cap exceeded')
    return dict(known_cny=round(known,8),unknown_cny=round(unknown,8),exposure_cny=round(known+unknown,8),
       prior_known_cny=prior['known_cny'],prior_unknown_cny=prior['unknown_reserve_cny'],
       new_known_cny=round(current,8),new_unknown_cny=round(settled+active_reserve,8),inflight=len(starts-ends),
       http_attempts=prior['http_attempts']+len(starts),new_attempts=len(starts),
       retries=prior['retries']+sum(a['attempt']>1 for a in attempts),
       input_tokens=prior['input_tokens']+sum((a.get('usage') or {}).get('prompt_tokens',0) for a in attempts),
       output_tokens=prior['output_tokens']+sum((a.get('usage') or {}).get('completion_tokens',0) for a in attempts),
       cap_cny=42)


def pilot_report(cells,records,expense):
    details=[]
    for c in cells:
        r=records[c['cell_id']]
        require(r['status'] in ('ok','transport_failure'),'Unfinished pilot')
        ok=r['status']=='ok'
        details.append(dict(qid=c['qid'],arm=c['arm'],cell_id=c['cell_id'],status=r['status'],
               primary=parsed(r.get('answer'),c['question_type']) if ok else None,
               original=parsed(r.get('answer'),c['question_type'],original=True) if ok else None,
               truncated=r.get('finish_reason')=='length',usage=r.get('usage'),attempts=r['attempts']))
    # The historical cost projection counts each already-run pilot cell just once.
    projection=old.evaluate_pilot(cells,records,expense)
    invalid=sum(r['status']=='ok' and (r['primary'] is None or r['truncated']) for r in details)
    original_invalid=sum(r['status']=='ok' and (r['original'] is None or r['truncated']) for r in details)
    lost=sum(r['status']=='transport_failure' for r in details)
    price=projection['total_cny_if_lists_enabled']
    require(len(details)==len({r['qid'] for r in details})==10,'Wrong pricing sample')
    failed=[]
    if invalid>1:failed.append('parse')
    if lost>2:failed.append('transport')
    if price is None or price>38:failed.append('price')
    return dict(passed=not failed,stop_reasons=failed,cells=details,received=10-lost,invalid_or_truncated=invalid,
                legacy_invalid_or_truncated=original_invalid,terminal_transport_failures=lost,
                enabled_estimate_cny=price,disabled_estimate_cny=projection['total_cny_if_lists_disabled'],
                arm_means=projection['arms'],cost=expense,thresholds=dict(invalid=1,transport=2,estimate_cny=38))


def checkpoint(phase,cells,completed,client,*,terminal=False):
    info=dict(phase=phase,completed=completed,total=len(cells),at=engine.now(),reason=client.reason)
    with client.lock:
        info['budget']=client.budget_snapshot()
    put(PUBLIC/'checkpoint.json',info,mutable=True)
    if terminal or completed%25==0:
        snapshot=PUBLIC/'checkpoints'/(phase+'_'+stamp()+'.json')
        put(snapshot,info)
    return info


def close(phase,cells):
    private={}; public={}
    for c in cells:
        name=c['cell_id']
        require(engine.state(c) in ('ok','transport_failure'),'Cannot close incomplete phase')
        publish_cell(c)
        p=PRIVATE/'responses'/(name+'.json')
        private[name]=sha(p)
        exported=PUBLIC/'responses'/p.name
        require(read(exported)['private_file_sha256']==private[name],'Response export differs')
        public[name]=sha(exported)
    result=dict(phase=phase,count=len(cells),private_response_sha256=private,public_response_sha256=public,
                costs=costs(),targets_for_this_split_read=False)
    put(AM/(phase+'_closed.json'),result)
    sidecar(AM/(phase+'_closed.json'))


def dispatch(phase,plan,guard):
    global active
    cells=plan['cells']
    if phase=='pricing':
        lookup={c['cell_id']:c for c in cells}
        cells=[lookup[n] for n in plan['pilot']]
    ended=AM/(phase+'_closed.json')
    if ended.exists():
        verify_sidecar(ended)
        return
    for c in cells:
        s=engine.state(c)
        if s in ('unknown_dispatch','invalid_attempt_log','invalid_response_log'):
            publish_cell(c)
            put(AM/('interrupted_'+stamp()+'.json'),dict(cell=c['cell_id'],state=s,costs=costs()))
            raise RuntimeError('Unknown or inconsistent dispatch; original records and reserve retained')
    carry=read(OUT/'PRICING_COSTS.json')
    configure_budget(carry)
    endpoint,key=k.credentials.config()
    require(endpoint==plan['endpoint'],'Beijing endpoint changed')
    client=Client(endpoint,key,guard,carry)
    active=client
    remain=[c for c in cells if engine.state(c) not in ('ok','transport_failure')]
    done=len(cells)-len(remain)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs={pool.submit(client.request,c):c for c in remain}
            for job in as_completed(jobs):
                c=jobs[job]
                try:
                    state=job.result()
                    if state in ('ok','transport_failure'):
                        publish_cell(c)
                        done+=1
                        checkpoint(phase,cells,done,client)
                        print(phase,done,'/',len(cells),c['cell_id'],state,flush=True)
                except Exception as exc:
                    client.halt('worker_error')
                    put(AM/'runner_errors'/(stamp()+'.json'),dict(cell=c['cell_id'],error_type=type(exc).__name__,
                        message=str(exc).replace(key,'[redacted]')))
    finally:
        active=None
        for c in cells:
            publish_cell(c)
        cp=checkpoint(phase,cells,done,client,terminal=True)
        for filename in ('budget_ledger.json','budget_stop.json'):
            f=PRIVATE/filename
            if f.exists():put(PUBLIC/filename,f.read_bytes(),mutable=True)
    if client.reason:
        put(AM/('stop_'+stamp()+'.json'),dict(checkpoint=cp,costs=costs()))
        raise RuntimeError('Dispatch stopped: '+client.reason)
    require(done==len(cells),'Unfinished queue')
    if phase=='pricing':
        records={c['cell_id']:read(PRIVATE/'responses'/(c['cell_id']+'.json')) for c in cells}
        gate=pilot_report(cells,records,costs())
        put(AM/'PILOT.json',gate)
        sidecar(AM/'PILOT.json')
        print('Pricing gate',gate['passed'],gate['stop_reasons'],flush=True)
    close(phase,cells)


def run(stage):
    kind='development' if stage in ('development','pricing') else 'formal'
    plan,guard=load(kind)
    with engine.runner_lock():
        if kind=='development':
            dispatch('pricing',plan,guard)
            verify_sidecar(AM/'PILOT.json')
            if not read(AM/'PILOT.json')['passed'] or stage=='pricing':return
        dispatch(kind,plan,guard)


def launch(stage):
    load('formal' if stage=='formal' else 'development')
    LOCAL.mkdir(exist_ok=True,parents=True)
    log=LOCAL/(stage+'_'+stamp()+'.log')
    with log.open('xb') as stream:
        child=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',str(Path(__file__).resolve()),
                                'run',stage],stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                                start_new_session=True,close_fds=True,cwd=ROOT)
    put(OUT/'run.pid',(str(child.pid)+'\n').encode(),mutable=True)
    print(child.pid,log,flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('freeze','run','launch'))
    cli.add_argument('stage',nargs='?',choices=('pricing','development','formal'),default='development')
    args=cli.parse_args()
    if args.action=='freeze':
        freeze_development()
    elif args.action=='launch':
        launch(args.stage)
    else:
        def stop(sig,frame):
            if active is not None:active.halt('signal_stop')
        signal.signal(signal.SIGTERM,stop)
        signal.signal(signal.SIGINT,stop)
        run(args.stage)
