#!/usr/bin/env python3
"""New recovery batch: preserve all earlier artifacts, use the original frozen cells."""
import base64, collections, json, statistics, threading, time
from pathlib import Path
import requests
import baseline_v1 as b
BASE=b.OUT
OUT=BASE/'resume_20261102_01'
def write(p,obj):
    p=Path(p);assert p.is_relative_to(OUT)
    p.parent.mkdir(parents=True,exist_ok=True)
    assert not p.exists(),f'Will not overwrite {p}'
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def prepare():
    if (OUT/'resume_plan.json').exists():return b.read(OUT/'resume_plan.json')
    old={p.stem:b.read(p) for p in (BASE/'responses').glob('*.json')};plan=b.read(BASE/'request_plan.json')
    assert b.sha(BASE/'eval_set.json')==b.read(BASE/'sampling_plan.json')['eval_set_sha256']
    for rel,h in b.read(BASE/'frozen_hashes.json').items():assert b.sha(BASE/rel)==h,rel
    jobs=[c for c in plan['cells'] if old.get(c['cell_id'],{}).get('status')!='ok']
    hist=[b.read(p) for p in (BASE/'attempts').glob('*.json')];known=sum((x['usage']['prompt_tokens']+10*x['usage']['completion_tokens'])/1e6 for x in hist if x.get('usage'))
    counts=collections.Counter(c['config'] for c in jobs);expected=0.;upper=0.;tokens={}
    for c,n in counts.items():
        src='A' if c=='A_repeat' else c;uu=[x['usage'] for x in hist if x['config']==src and x.get('usage')]
        ip=statistics.mean(x['prompt_tokens'] for x in uu);op=statistics.mean(x['completion_tokens'] for x in uu);cap=1.25*max(x['prompt_tokens'] for x in uu)
        expected+=n*(ip+10*op)/1e6;upper+=n*(cap+2560)/1e6;tokens[c]=dict(n=n,mean_input=ip,mean_output=op,input_conservative=cap)
    estimate=dict(created_at=b.now(),pending=dict(counts),known_previous_nominal_cny=known,additional_expected_cny=expected,additional_conservative_cny=upper,combined_conservative_cny=known+upper,budget_cny=30,allowed=known+upper<=30,token_basis=tokens,billing='实际账单及历史无usage/中断调用费用未知；按未缓存标价估算',retry='最多3次指数退避；预算计入所有历史reserved金额，并为新请求预留；账户错误立即停止整批')
    protected={str(p.relative_to(b.ROOT)):b.sha(p) for p in b.ROOT.rglob('*') if p.is_file() and not p.is_relative_to(OUT)}
    write(OUT/'protected_files_sha256.json',protected);write(OUT/'cost_estimate.json',estimate)
    (OUT/'cost_estimate.md').write_text(f"# 充值后续跑 dry run\n\n时间：{b.now()}。本步无模型调用。保留历史341条成功结果，冻结剩余{len(jobs)}个单元：{dict(counts)}。抽样、输入和参数不变。\n\n按历史各配置实测平均usage估计新增¥{expected:.4f}；按历史最大输入×1.25、每条输出256token估计新增¥{upper:.4f}。加已知历史标价¥{known:.4f}，保守合计¥{known+upper:.4f}，低于30元。未知失败/中断账单仍未知。每次新尝试预算预留A¥0.005/P¥0.025，包含历史预留，达到30元停止。\n")
    frozen=dict(created_at=b.now(),user_reported='account recharged; user requests recovery verification',source_plan_sha256=b.sha(BASE/'request_plan.json'),source_eval_sha256=b.sha(BASE/'eval_set.json'),source_repeat_sha256=b.sha(BASE/'repeat_subset.json'),source_input_hashes_sha256=b.sha(BASE/'frozen_hashes.json'),preserved_successes=341,pending=jobs,endpoint=plan['endpoint'],policy='New batch after external account state change, prior attempts immutable. First success per cell, no answer-based choice. Up to3 retries per new request; no cached answers for repeat. A/P first, repeat after full A/P barrier.')
    write(OUT/'resume_plan.json',frozen);(OUT/'resume_plan.sha256').write_text(b.sha(OUT/'resume_plan.json')+'  resume_plan.json\n')
    return frozen
class Client:
    def __init__(self):
        self.plan=prepare();assert b.read(OUT/'cost_estimate.json')['allowed']
        self.stop=threading.Event();self.lock=threading.Lock()
        self.reserved=sum(b.read(p).get('reserved_cost_cny',0) for p in (BASE/'attempts').glob('*.json'))
        self.reserved+=sum(b.read(p).get('reserved_cost_cny',0) for p in (OUT/'attempt_starts').glob('*.json'))
        cfg=b.run.load_config(b.ROOT/'.env.mainland');self.key=cfg.get('VLM_API_KEY') or cfg.get('DASHSCOPE_API_KEY');assert self.key
        self.endpoint=cfg.get('VLM_API_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
        if not self.endpoint.endswith('/chat/completions'):self.endpoint=self.endpoint.rstrip('/')+'/chat/completions'
        assert self.endpoint==self.plan['endpoint'],'Endpoint must stay identical'
    def request(self,cell):
        cid=cell['cell_id'];dest=OUT/'responses'/f'{cid}.json'
        if dest.exists():return b.read(dest)['status']
        if self.stop.is_set():return 'not_started_circuit_open'
        content=[{'type':'text','text':cell['prompt']}]+[{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(Path(p).read_bytes()).decode()}} for p in cell['images']]
        if cell['config']=='P':content=content[1:]+content[:1]
        payload=dict(cell['generation'],messages=[dict(role='user',content=content)]);data=json.dumps(payload,ensure_ascii=False).encode();assert len(data)<16*1024*1024
        record=dict(cell,endpoint=self.endpoint,request_body_sha256=b.hashlib.sha256(data).hexdigest(),request_bytes=len(data),image_sha256=[b.sha(p) for p in cell['images']],content_order='images thentext' if cell['config']=='P' else 'text thenimage')
        qp=OUT/'requests'/f'{cid}.json'
        if not qp.exists():write(qp,record)
        else:assert b.read(qp)==record
        session=requests.Session();session.trust_env=False
        for attempt in range(1,5):
            if self.stop.is_set():return 'not_started_circuit_open'
            ap=OUT/'attempts'/f'{cid}_{attempt}.json';sp=OUT/'attempt_starts'/f'{cid}_{attempt}.json'
            if ap.exists():continue
            if sp.exists():self.stop.set();raise RuntimeError('Prior started attempt has unknown completion; do not silently repeat')
            reserve=.025 if cell['config']=='P' else .005
            with self.lock:
                if self.reserved+reserve>30:self.stop.set();return 'budget_stopped'
                self.reserved+=reserve
            rec=dict(cell_id=cid,config=cell['config'],scene_id=cell['scene_id'],qid=cell['qid'],attempt=attempt,started_at=b.now(),request_file=str(qp),reserved_cost_cny=reserve)
            write(sp,dict(rec,status='started',request_text=cell['prompt'],image_paths=cell['images'],http_status=None,usage=None,raw_response=None))
            start=time.perf_counter();retry=False
            try:
                response=session.post(self.endpoint,headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},data=data,timeout=(20,180))
                rec.update(http_status=response.status_code,raw_response=response.text,latency_seconds=time.perf_counter()-start)
                try:body=response.json()
                except ValueError:body={}
                rec.update(response_json=body,usage=body.get('usage'))
                if response.status_code==200 and body.get('choices'):
                    answer,usage,rid,finish=b.run.parse_response('qwen',body);rec.update(status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish);write(ap,rec)
                    write(dest,dict(cell,status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish,http_status=200,latency_seconds=rec['latency_seconds'],attempts=attempt,raw_response_file=str(ap),completed_at=b.now(),batch='recovery_after_recharge'));return 'ok'
                rec['status']='transport_failure';write(ap,rec)
                code=(body.get('error') or {}).get('code')
                if code in ['Arrearage','AccessDenied.Unpurchased']:
                    self.stop.set();write(dest,dict(cell,status='transport_failure',answer=None,attempts=attempt,last_attempt_file=str(ap),error_code=code,completed_at=b.now()));return 'account_blocked'
                retry=response.status_code in [403,408,409,429,500,502,503,504]
            except requests.RequestException as exc:
                rec.update(status='transport_failure',http_status=None,raw_response=None,usage=None,error=type(exc).__name__+': '+str(exc),latency_seconds=time.perf_counter()-start);write(ap,rec);retry=True
            if not retry or attempt==4:
                write(dest,dict(cell,status='transport_failure',answer=None,attempts=attempt,last_attempt_file=str(ap),completed_at=b.now()));return 'transport_failure'
            time.sleep(2**(attempt-1))
        return 'prior_attempts_exhausted'
def probe():
    client=Client();cell=client.plan['pending'][0];status=client.request(cell)
    result=b.read(OUT/'responses'/f"{cell['cell_id']}.json")
    report=dict(checked_at=b.now(),status=status,cell_id=cell['cell_id'],config=cell['config'],http_status=result.get('http_status'),answer=result.get('answer'),usage=result.get('usage'),latency_seconds=result.get('latency_seconds'),counts_towards_original_frozen_evaluation=True)
    write(OUT/'recovery_check.json',report);print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':probe()
