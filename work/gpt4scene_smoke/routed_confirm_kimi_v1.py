"""One-shot model eligibility check using only the 570-question development split."""
import argparse
import base64
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import requests

import analysis_v2_experiment as transport
import vsi_v1_runtime as credentials
import vsi_v1_scoring as official
import vsi_v2_inputs as development
from vsi_objlist_v1_inputs import reject_references
from vsi_v3_select_available import reasoning_evidence


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/routed_confirm_kimi_v1'
DEV = ROOT / 'results/vsi_v2'
CATALOG = ROOT / 'results/vsi_v3/available_models.json'
BASE = '664e21b07d81f82b9c45d587c1ded0aa9319eb3d'
GENERATE = dict(model='kimi-k2.5', temperature=0, top_p=1, enable_thinking=False, max_tokens=256)
CAP_MICRO = 30_000_000
PROBE_RESERVE = 1_000_000
sha, read = transport.sha, transport.read


def require(test, message):
    if not test:
        raise ValueError(message)


def put(path, data, mutable=False):
    """Publish a complete fsynced file; terminal evidence is write-once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    b = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False, indent=2)+'\n').encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.pending_', delete=False) as f:
        name = f.name
        try:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())
            if mutable:
                os.replace(name, path)
            else:
                try:
                    os.link(name, path)
                except FileExistsError:
                    require(path.read_bytes() == b, 'Immutable file differs: '+path.name)
        finally:
            Path(name).unlink(missing_ok=True)


def frozen_blob(path):
    name = str(path.relative_to(ROOT))
    actual = subprocess.check_output(['git','hash-object',str(path)], cwd=ROOT)
    expected = subprocess.check_output(['git','rev-parse',BASE+':./'+name], cwd=ROOT)
    require(actual == expected, 'Historical file differs: '+name)


def evidence():
    """Load only a reference-free development projection and its public request manifest."""
    plan_path = DEV/'test_request_plan.json'  # vsi_v2 named the present 570 development questions "test".
    receipt = DEV/'test_request_plan.sha256.json'
    selection = DEV/'selection.json'
    for path in (receipt, selection, CATALOG):
        frozen_blob(path)
    require(sha(plan_path) == read(receipt)['sha256'], 'Development input manifest differs')
    questions = DEV/'local_data/questions.json'
    require(sha(questions) == read(selection)['answer_free_questions_sha256'], 'Development question projection differs')
    rows = read(questions)['test']
    reject_references(rows)
    require(len(rows) == len({q['id'] for q in rows}) == 570, 'Wrong development split')
    q = min((r for r in rows if r['question_type']=='object_rel_distance'), key=lambda r:r['id'])
    prior = read(plan_path)
    cells = [c for c in prior['cells'] if c['qid']==q['id'] and c['config']=='R_G32']
    require(len(cells)==1 and cells[0]['scene_id']==q['scene_name'], 'Development frame set ambiguous')
    c = cells[0]
    prompt = development.prompt(q)
    require(hashlib.sha256(prompt.encode()).hexdigest()==c['prompt_sha256'], 'Development prompt differs')
    frames = [dict(path=str(Path(p).relative_to(ROOT)),sha256=h)
              for p,h in zip(c['images'],c['image_sha256'],strict=True)]
    require(len(frames)==32, 'Expected the full 32-frame request')
    require(GENERATE['model'] in read(CATALOG)['models'], 'Model missing from original catalog')
    return q, prompt, frames, prior['endpoint']


def wire(prompt, frames):
    content=[]
    for item in frames:
        data=(ROOT/item['path']).read_bytes()
        require(hashlib.sha256(data).hexdigest()==item['sha256'], 'Image bytes differ')
        content.append(dict(type='image_url',image_url={'url':'data:image/jpeg;base64,'+base64.b64encode(data).decode('ascii')}))
    require(len(content)==32, 'Wrong image count')
    content.append(dict(type='text',text=prompt))
    blob=json.dumps(dict(GENERATE,messages=[dict(role='user',content=content)]),ensure_ascii=False).encode()
    require(len(blob)<16*1024*1024,'Payload too large')
    return blob


def freeze():
    q,prompt,frames,_=evidence()
    payload=wire(prompt,frames)
    files=(OUT/'CALIBRATION_PLAN.md',OUT/'DISCLOSURE.md',Path(__file__).resolve(),
           ROOT/'test_routed_confirm_kimi_v1.py',ROOT/'vsi_v1_scoring.py',ROOT/'vsi_v2_inputs.py',
           ROOT/'vsi_v1_inputs.py',ROOT/'vsi_v1_runtime.py',ROOT/'vsi_v3_select_available.py',
           ROOT/'analysis_v2_experiment.py',DEV/'test_request_plan.sha256.json',CATALOG)
    put(OUT/'probe_plan.json',dict(base=BASE,question_id=q['id'],scene=q['scene_name'],task=q['question_type'],
        source='vsi_v2 570 development questions, smallest relative-distance ID, R_G32',
        generation=GENERATE,images=frames,prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        request_body_sha256=hashlib.sha256(payload).hexdigest(),request_bytes=len(payload),
        sources={str(p.relative_to(ROOT)):sha(p) for p in files},max_http_attempts=1,
        read_timeout_seconds=180,connect_timeout_seconds=20,reservation_cny=1,budget_cny=30))
    put(OUT/'probe_plan.sha256',(sha(OUT/'probe_plan.json')+'  probe_plan.json\n').encode())
    put(OUT/'CALIBRATION_PLAN.sha256',(sha(OUT/'CALIBRATION_PLAN.md')+'  CALIBRATION_PLAN.md\n').encode())


def checks(http, body, task, options):
    error=body.get('error') or {}
    answer,finish='',None
    ok=http==200 and bool(body.get('choices')) and not error
    if ok:
        answer,_,finish=transport.parse_answer(body)
    parsed=official.parsed_answer(answer,task,options) if ok else None
    signs=reasoning_evidence(body) if ok else []
    usage=body.get('usage') or {}
    details=usage.get('prompt_tokens_details') or {}
    image_count=details.get('image_count',usage.get('image_count'))
    if image_count is None and isinstance(details.get('images'),list):
        image_count=len(details['images'])
    error_text=str(error).lower()
    rejected_params=[p for p in ('temperature','top_p') if p in error_text]
    rejected_images=bool(error and any(s in error_text for s in ('too many images','maximum number of images','image count','number of images','image limit')))
    echoed=body.get('parameters') or {}
    mismatch=any(p in echoed and echoed[p]!=GENERATE[p] for p in ('temperature','top_p'))
    return dict(
        a={'status':'pass' if ok and finish!='length' and image_count in (None,32) else 'fail',
           'request_images':32,'provider_image_count':image_count,'http_status':http,'image_limit_error':rejected_images,
           'provider_image_tokens':details.get('image_tokens',usage.get('image_tokens')),'finish_reason':finish},
        b={'status':('pass' if parsed is not None and finish!='length' else 'fail') if ok else 'unverified',
           'parsed_final_answer':parsed,'scored':False},
        c={'status':('fail' if signs else 'pass') if ok else 'unverified',
           'enable_thinking_sent':False,'reasoning_evidence':signs if ok else None},
        d={'status':('fail' if mismatch or rejected_params else 'pass') if ok else ('fail' if rejected_params else 'unverified'),
           'temperature_sent':0,'top_p_sent':1,'parameters_named_in_error':rejected_params,
           'provider_parameter_echo':{k:echoed[k] for k in ('temperature','top_p') if k in echoed}})


def money(usage):
    if not isinstance(usage,dict):
        return None
    a,b=usage.get('prompt_tokens'),usage.get('completion_tokens')
    if not all(type(n) is int and n>=0 for n in (a,b)):
        return None
    cached=(usage.get('prompt_tokens_details') or {}).get('cached_tokens',0)
    require(type(cached) is int and 0<=cached<=a,'Invalid cache accounting')
    return round((4*(a-cached)+.8*cached+21*b)/1e6,8)


def ledger(known, reserved, active):
    require(known+reserved<=CAP_MICRO/1e6, 'Budget cap exceeded')
    return dict(http_attempts=1,budget_cny=30,known_usage_cny=known,unknown_or_inflight_reserve_cny=reserved,
                exposure_cny=round(known+reserved,8),inflight=active,
                cny_per_million_tokens={'uncached_input':4,'cached_input':.8,'output':21},
                reserve_per_probe_cny=PROBE_RESERVE/1e6)


def dispatch(q, raw, endpoint, key):
    attempt_path=OUT/'attempt.json'
    start_path=OUT/'attempt_start.json'
    if attempt_path.exists():
        require(start_path.exists(),'Attempt without a start')
        return read(attempt_path)
    require(not start_path.exists(),'Prior dispatch has unknown completion; original reserve retained; no resend')
    start=dict(at=transport.now(),attempt=1,qid=q['id'],model=GENERATE['model'],frames=32,
               request_body_sha256=hashlib.sha256(raw).hexdigest(),reserve_cny=1,status='dispatched')
    put(start_path,start)
    put(OUT/'budget_ledger.json',ledger(0,1,True),mutable=True)
    before=time.monotonic()
    record=dict(attempt=1,http_status=None,response_json={},raw_response=None,transport_error=None)
    with requests.Session() as session:
        session.trust_env=False
        try:
            response=session.post(endpoint,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},
                                  data=raw,timeout=(20,180),allow_redirects=False)
            record['http_status']=response.status_code
            record['raw_response']=transport.redact_secret(response.text,key)
            try:
                parsed=response.json()
            except ValueError:
                parsed={}
            if isinstance(parsed,dict):
                record['response_json']=transport.redact_secret(parsed,key)
        except requests.RequestException as e:
            record['transport_error']={'type':type(e).__name__,'message':transport.redact_secret(str(e),key)}
    record.update(completed_at=transport.now(),latency_seconds=round(time.monotonic()-before,3),
                  request_body_sha256=start['request_body_sha256'])
    put(attempt_path,record)
    return record


def verify_plan():
    pp=OUT/'probe_plan.json'
    require((OUT/'probe_plan.sha256').read_text().split()==[sha(pp),'probe_plan.json'],'Probe freeze differs')
    doc=read(pp)
    for path,value in doc['sources'].items():
        require(sha(ROOT/path)==value, 'Frozen file differs: '+path)
    return doc


def probe():
    doc=verify_plan()
    q,prompt,frames,old_endpoint=evidence()
    raw=wire(prompt,frames)
    require(doc['generation']==GENERATE and doc['images']==frames and doc['question_id']==q['id']
            and hashlib.sha256(raw).hexdigest()==doc['request_body_sha256'],'Request differs from freeze')
    endpoint,key=credentials.config()
    require(endpoint==old_endpoint,'Expected the same Beijing endpoint as the original development run')
    with (OUT/'probe.lock').open('a+b') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        attempt=dispatch(q,raw,endpoint,key)
        body=attempt['response_json']
        check=checks(attempt['http_status'],body,q['question_type'],q['options'])
        cost=money(body.get('usage'))
        budget=ledger(cost or 0,1 if cost is None else 0,False)
        put(OUT/'budget_ledger.json',budget,mutable=True)
        gate=dict(requested_model=GENERATE['model'],returned_model=body.get('model'),qid=q['id'],checks=check,
                  passed=all(v['status']=='pass' for v in check.values()),error=body.get('error'),
                  transport_error=attempt['transport_error'],usage=body.get('usage'),budget=budget,
                  development_requests=1,holdout_requests=0,answers_scored=0,probe_attempt_sha256=sha(OUT/'attempt.json'))
        put(OUT/'MODEL_CHECK.json',gate)
        print(json.dumps({k:gate[k] for k in ('requested_model','returned_model','passed','checks')},ensure_ascii=False))


def launch():
    verify_plan()
    if (OUT/'MODEL_CHECK.json').exists():
        print('Probe already terminal');return
    local=OUT/'local_data'
    local.mkdir(exist_ok=True)
    log=local/('probe_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.log')
    with log.open('xb') as stream:
        proc=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',
                               str(Path(__file__).resolve()),'probe'],stdin=subprocess.DEVNULL,
                              stdout=stream,stderr=subprocess.STDOUT,cwd=ROOT,start_new_session=True,close_fds=True)
    put(OUT/'run.pid',(str(proc.pid)+'\n').encode(),mutable=True)
    print('Probe PID',proc.pid,'log',log)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('freeze','probe','launch'))
    command=parser.parse_args().action
    {'freeze':freeze,'probe':probe,'launch':launch}[command]()
