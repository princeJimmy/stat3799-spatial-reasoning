"""Streaming reasoning adapter over the existing immutable attempt/budget engine."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

import requests
import vsi_reason_pilot_v1_inputs as i
import vsi_v1_scoring as scoring

ROOT, OUT, LOCAL = i.ROOT, i.OUT, i.LOCAL
PRIVATE = LOCAL / 'runtime'
spec = importlib.util.spec_from_file_location('_reason_original_runtime', ROOT/'vsi_v1_runtime.py')
base = importlib.util.module_from_spec(spec); spec.loader.exec_module(base)
base.ROOT,base.OUT,base.LOCAL,base.PRIVATE,base.inputs = ROOT,OUT,LOCAL,PRIVATE,i
engine=base.engine
engine.OUT,engine.BUDGET_MICROCNY=PRIVATE,30_000_000
engine.write=base.raw_write
read,write,sha=engine.read,engine.write,engine.sha
active_client=None


def known_cost(usage):
    if not isinstance(usage,dict): return None
    a,b=usage.get('prompt_tokens'),usage.get('completion_tokens')
    if any(not isinstance(v,int) or isinstance(v,bool) or v<0 for v in (a,b)): return None
    if a>256000: raise ValueError('Observed input outside frozen pricing tier')
    return a*2+b*12


engine.known_usage_microcny=known_cost


def output_tokens(usage, thinking, reasoning):
    usage=usage or {}; total=usage.get('completion_tokens')
    details=usage.get('completion_tokens_details') or {}
    reasoning_tokens=details.get('reasoning_tokens')
    text_tokens=details.get('text_tokens',total)
    if isinstance(reasoning_tokens,int) and isinstance(text_tokens,int) and 0<=reasoning_tokens<=text_tokens:
        return dict(reasoning_tokens=reasoning_tokens,answer_tokens=text_tokens-reasoning_tokens,
                    output_tokens=total,split_source='provider_usage_details')
    if not thinking and not reasoning and isinstance(total,int):
        return dict(reasoning_tokens=0,answer_tokens=total,output_tokens=total,split_source='thinking_disabled')
    return dict(reasoning_tokens=None,answer_tokens=None,output_tokens=total,split_source='unknown_not_estimated')


def config():
    values={}
    for line in (ROOT/'.env').read_text().splitlines():
        name,sep,value=line.strip().removeprefix('export ').partition('=')
        if sep: values[name.strip()]=value.strip().strip('\"\'')
    endpoint=values.get('VLM_API_URL','')
    if endpoint and not endpoint.endswith('/chat/completions'):
        endpoint=endpoint.rstrip('/')+'/chat/completions'
    p=urlsplit(endpoint)
    if p.scheme!='https' or p.query or p.username or not (p.hostname=='dashscope.aliyuncs.com' or (p.hostname or '').endswith('.cn-beijing.maas.aliyuncs.com')):
        raise ValueError('Expected frozen Beijing HTTPS endpoint')
    if not values.get('DASHSCOPE_API_KEY'): raise ValueError('Missing key in ignored .env')
    return endpoint,values['DASHSCOPE_API_KEY']


def require_plan():
    i.check_plan()
    if (OUT/'RUN_CLOSED.json').exists(): raise ValueError('Run already closed; no further dispatch')
    for name in ('PLAN.md','PLAN.sha256'):
        for revision in ('HEAD','origin/main'):
            body=subprocess.check_output(['git','show',f'{revision}:./results/vsi_reason_pilot_v1/{name}'],cwd=ROOT)
            if body!=(OUT/name).read_bytes(): raise ValueError('PLAN not committed/pushed or changed')


class InferenceGuard:
    def __call__(self,event,args):
        if event!='open' or isinstance(args[0],int): return
        p=Path(os.fsdecode(args[0])).resolve()
        if p.suffix in ('.parquet','.pt') or p.name in ('paired_scores.json','per_question_results.json','scores.json'):
            raise RuntimeError('Answer/annotation access forbidden during inference: '+str(p))
        if any(p.is_relative_to(ROOT/'results'/d) for d in ('vsi_v1','vsi_metric_confirm_v1','vsi_metric_confirm_v2','metric_tool_check_v1','metric_tool_check_v2','offline_fusion_v1')):
            raise RuntimeError('Other experiment result access forbidden during inference: '+str(p))


class SSECollector:
    def __init__(self):
        self.content=[];self.reasoning=[];self.raw=[];self.done=False
        self.finish=None;self.usage=None;self.model=None;self.response_id=None;self.fingerprint=None
        self.models=set();self.error=None

    def feed(self,line):
        self.raw.append(line)
        if not line.startswith('data:'): return
        data=line[5:].strip()
        if data=='[DONE]': self.done=True;return
        body=json.loads(data)
        if body.get('error'): self.error=body['error']
        if body.get('usage') is not None:self.usage=body['usage']
        if body.get('model'):self.model=body['model'];self.models.add(body['model'])
        if body.get('id'):self.response_id=body['id']
        if body.get('system_fingerprint') is not None:self.fingerprint=body['system_fingerprint']
        for choice in body.get('choices',[]):
            if choice.get('index',0)!=0: raise ValueError('Unexpected multiple choice stream')
            delta=choice.get('delta') or {}
            if delta.get('content'):self.content.append(delta['content'])
            if delta.get('reasoning_content'):self.reasoning.append(delta['reasoning_content'])
            if choice.get('finish_reason') is not None:self.finish=choice['finish_reason']

    def fields(self):
        return dict(answer=''.join(self.content),reasoning_content=''.join(self.reasoning),
                    finish_reason=self.finish,usage=self.usage,returned_model=self.model,
                    returned_models=sorted(self.models),system_fingerprint=self.fingerprint,
                    response_id=self.response_id,raw_response='\n'.join(self.raw),
                    stream_done=self.done,stream_error=self.error)


def payload_for(cell):
    content=[dict(type='image_url',image_url=dict(url='data:image/jpeg;base64,'+
             base64.b64encode(Path(p).read_bytes()).decode('ascii'))) for p in cell['images']]
    content.append(dict(type='text',text=cell['prompt']))
    return dict(cell['generation'],messages=[dict(role='user',content=content)])


class Client(base.Client):
    def __init__(self,*args):
        super().__init__(*args)
        global active_client
        active_client=self

    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self),budget_cny=30,prices=i.PRICES,model=i.MODEL,
                    cost_note='completion_tokens already includes reasoning; no double billing')

    def settle(self,cell,number,record):
        try:
            if record['status']=='ok':
                if record.get('returned_model')!=i.MODEL or len(record.get('returned_models',[i.MODEL]))>1:
                    self.halt('unexpected_model')
                if known_cost(record.get('usage')) is None:self.halt('missing_usage')
                if not cell['generation']['enable_thinking'] and record.get('reasoning_content'):
                    self.halt('unexpected_reasoning_in_disabled_condition')
            if record.get('http_status') in (401,403):self.halt('api_access_denied')
            if record.get('http_status')==400:self.halt('parameter_or_input_error')
            with self.slots:
                if record.get('http_status')==429 and self.limit==4:
                    self.limit=2
                    write(PRIVATE/'rate_limit.json',dict(workers=2,at=engine.now(),cell_id=cell['cell_id']))
                    print('HTTP 429: concurrency lowered to 2',flush=True)
            engine.Client.settle(self,cell,number,record)
            cost=known_cost(record.get('usage'))
            if cost is not None and cost>cell['reserved_cost_microcny']:self.halt('usage_exceeds_reservation')
        finally:self.release()

    def finish(self,cell,attempt,number):
        dest=PRIVATE/'responses'/f'{cell["cell_id"]}.json'
        result=dict(cell,status=attempt['status'],attempts=number,completed_at=engine.now())
        for k in ('answer','reasoning_content','usage','response_id','finish_reason','http_status','latency_seconds',
                  'returned_model','system_fingerprint','token_breakdown','original_reserve_microcny',
                  'settled_known_microcny','uncertain_reserve_microcny','stream_done','error_type'):
            result[k]=attempt.get(k)
        result['raw_response_file']=str(engine.attempt_paths(cell['cell_id'],number)[1])
        if not dest.exists():write(dest,result)
        elif read(dest)['cell_sha256']!=cell['cell_sha256']:raise ValueError('Existing response identity mismatch')
        return result['status']

    def request(self,cell):
        current=engine.state(cell)
        if current in ('unknown_dispatch','invalid_attempt_log','invalid_response_log'):
            self.halt(current);return current
        if current in ('ok','transport_failure'):return current
        for number in range(1,5):
            _,path=engine.attempt_paths(cell['cell_id'],number)
            if path.exists():
                a=read(path)
                if a['status']=='ok' or not a.get('retry_allowed') or number==4:return self.finish(cell,a,number)
        if self.stop.is_set():return 'not_started'
        raw=json.dumps(payload_for(cell),ensure_ascii=False).encode()
        if len(raw)>=16*1024*1024:raise ValueError('Request exceeds frozen 16MiB bound')
        request=dict(cell,endpoint=self.endpoint,request_body_sha256=hashlib.sha256(raw).hexdigest(),
                     request_bytes=len(raw),content_order='images then text')
        qp=PRIVATE/'requests'/f'{cell["cell_id"]}.json'
        if qp.exists():
            if read(qp)!=request:raise ValueError('Request bytes changed')
        else:write(qp,request)
        session=requests.Session();session.trust_env=False
        try:
            for number in range(1,5):
                started,completed=engine.attempt_paths(cell['cell_id'],number)
                if completed.exists():continue
                if started.exists():self.halt('unknown_dispatch');return 'unknown_dispatch'
                if self.stop.is_set():return 'not_started'
                record=self.admit(cell,number,qp)
                if record is None:return 'budget_stopped' if self.reason=='budget_stopped' else 'not_started'
                began=time.perf_counter();collector=SSECollector();retry=False
                record.update(http_status=None,usage=None,answer='',reasoning_content='',finish_reason=None)
                try:
                    stream=cell['generation'].get('stream',False)
                    with session.post(self.endpoint,headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},
                                      data=raw,stream=stream,timeout=(20,180)) as response:
                        record['http_status']=response.status_code
                        if stream and response.status_code==200:
                            for raw_line in response.iter_lines():
                                if raw_line:
                                    collector.feed(engine.redact_secret(raw_line.decode('utf-8'),self.key))
                            record.update(collector.fields())
                            if not collector.done or collector.finish is None or collector.error:
                                record.update(status='transport_failure',error_type='IncompleteStream',retry_allowed=True)
                                retry=True
                            else:record.update(status='ok',retry_allowed=False)
                        else:
                            raw_text=engine.redact_secret(response.text,self.key)
                            try:body=json.loads(raw_text)
                            except ValueError:body={}
                            record.update(raw_response=raw_text,response_json=body,usage=body.get('usage'),returned_model=body.get('model'),
                                          system_fingerprint=body.get('system_fingerprint'),response_id=body.get('id'))
                            if response.status_code==200 and body.get('choices'):
                                answer,reasoning,finish=engine.parse_answer(body)
                                record.update(status='ok',answer=answer,reasoning_content=reasoning or '',finish_reason=finish,retry_allowed=False)
                            else:
                                retry=response.status_code in {408,409,429,500,502,503,504}
                                record.update(status='transport_failure',error=body.get('error'),retry_allowed=retry)
                except (requests.RequestException,ValueError,UnicodeDecodeError) as exc:
                    record.update(collector.fields())
                    retry=True
                    record.update(status='transport_failure',error_type=type(exc).__name__,
                                  error_message=engine.redact_secret(str(exc),self.key),retry_allowed=True)
                record['latency_seconds']=time.perf_counter()-began
                record['token_breakdown']=output_tokens(record.get('usage'),cell['generation']['enable_thinking'],record.get('reasoning_content'))
                record['raw_response_redaction']='exact runtime API key only'
                self.settle(cell,number,record)
                if record['status']=='ok':return self.finish(cell,record,number)
                if not retry or number==4:return self.finish(cell,record,number)
                if self.stop.wait(2**(number-1)):return 'not_started'
        finally:session.close()
        return 'attempts_exhausted'


def all_counts(plan):
    return {c:dict(Counter(engine.state(x) for x in plan['cells'] if x['config']==c)) for c in i.CONDITIONS}


def public_export():
    base.public_export()


def run(stage,max_questions=25):
    with engine.runner_lock():
        require_plan();plan=i.load_plan()
        if stage=='remaining' and not read(OUT/'pilot_gate.json')['passed']:raise ValueError('Pilot gate failed')
        selection=read(OUT/'selection.json')
        ids=set(selection['pilot_ids'] if stage=='pilot' else selection['remaining_ids'])
        unsafe=[c['cell_id'] for c in plan['cells'] if engine.state(c) in ('unknown_dispatch','invalid_attempt_log','invalid_response_log')]
        if unsafe:
            write(PRIVATE/'interrupted_cells.json',dict(cells=unsafe,status='unknown_completion',at=engine.now()),replace=True)
            public_export();raise RuntimeError('Unknown prior completion; retained, no automatic resend')
        pending=[c for c in plan['cells'] if c['qid'] in ids and engine.state(c) not in ('ok','transport_failure')]
        selected=set(list(dict.fromkeys(c['qid'] for c in pending))[:max_questions])
        jobs=[c for c in pending if c['qid'] in selected]
        endpoint,key=config()
        if endpoint!=plan['endpoint']:raise ValueError('Endpoint differs from frozen control')
        sources=dict(plan['sources'])
        for p in (OUT/'freeze.json',OUT/'freeze.sha256',LOCAL/'request_plan.json'):sources[str(p)]=sha(p)
        client=Client(endpoint,key,base.FrozenGuard(sources))
        batch=engine.now().replace(':','').replace('.','_')
        write(PRIVATE/'batches'/f'{batch}_start.json',dict(stage=stage,cells=[c['cell_id'] for c in jobs],workers=4))
        counts=Counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures={pool.submit(client.request,c):c for c in jobs}
            for future in as_completed(futures):
                cell=futures[future]
                try:status=future.result()
                except Exception as exc:
                    client.halt('runner_error');status='runner_error'
                    write(PRIVATE/'runner_errors'/f'{batch}_{cell["cell_id"]}.json',dict(type=type(exc).__name__,cell_id=cell['cell_id']))
                counts[status]+=1
                with client.lock:budget=client.budget_snapshot()
                write(PRIVATE/'checkpoint.json',dict(stage=stage,finished=sum(counts.values()),planned=len(jobs),
                      counts=all_counts(plan),stop_reason=client.reason,budget=budget),replace=True)
                print(json.dumps(dict(cell_id=cell['cell_id'],status=status,finished=sum(counts.values()),
                     planned=len(jobs),known_cny=budget['known_settled_cny'],reserve_cny=budget['uncertain_reserve_cny'])),flush=True)
        result=dict(stage=stage,counts=all_counts(plan),stop_reason=client.reason,budget=client.budget_snapshot())
        write(PRIVATE/'batches'/f'{batch}_result.json',result);public_export()
        return result


def pilot_summary(rows,attempts,selection,ledger):
    groups={};invalid={};stats={}
    for cond in i.CONDITIONS:
        group=[r for r in rows if r['config']==cond]
        bad=[]
        for row in group:
            valid=row['status']=='ok' and scoring.parsed_answer(row.get('answer') or '',row['question_type']) is not None
            if not valid or row.get('finish_reason')=='length':
                bad.append(dict(cell_id=row['cell_id'],parse_valid=valid,truncated=row.get('finish_reason')=='length',status=row['status']))
        invalid[cond]=dict(n=len(group),invalid_or_truncated=len(bad),rate=len(bad)/len(group),cells=bad)
        groups[cond]={}
        for task,n in i.COUNTS.items():
            cells=[r for r in group if r['question_type']==task];ids={r['cell_id'] for r in cells}
            calls=[r for r in attempts if r['cell_id'] in ids]
            known=[known_cost(r.get('usage')) for r in calls if known_cost(r.get('usage')) is not None]
            # At least one complete known-usage record per terminal pilot cell is required for an extrapolation.
            enough=all(known_cost(r.get('usage')) is not None for r in cells)
            groups[cond][task]=dict(n_cells=len(cells),n_attempts=len(calls),known_cost_cny=sum(known)/1e6,
                mean_known_cost_per_cell_cny=sum(known)/len(cells)/1e6 if enough else None,
                projected_remaining_cny=(n-len(cells))*sum(known)/len(cells)/1e6 if enough else None)
        usages=[r for r in group if known_cost(r.get('usage')) is not None]
        def mean_field(key):
            values=[(r.get('token_breakdown') or {}).get(key) for r in usages]
            return sum(values)/len(values) if values and all(v is not None for v in values) else None
        stats[cond]=dict(n=len(group),usage_n=len(usages),
            mean_prompt_tokens=sum(r['usage']['prompt_tokens'] for r in usages)/len(usages) if usages else None,
            mean_completion_tokens=sum(r['usage']['completion_tokens'] for r in usages)/len(usages) if usages else None,
            mean_reasoning_tokens=mean_field('reasoning_tokens'),mean_answer_tokens=mean_field('answer_tokens'))
    costs=[x['projected_remaining_cny'] for g in groups.values() for x in g.values()]
    projected=ledger['budget_exposure_cny']+sum(costs) if all(v is not None for v in costs) else None
    parsed=all(invalid[c]['rate']<=.1 for c in ('TH','THL'))
    return dict(passed=projected is not None and projected<=27 and parsed,
                projected_total_cny=projected,threshold_cny=27,budget_cny=30,
                pilot_known_cny=ledger['known_settled_cny'],pilot_unknown_cny=ledger['uncertain_reserve_cny'],
                weighted_by_task=True,groups=groups,conditions=stats,invalid=invalid,
                returned_models=sorted({r.get('returned_model') for r in attempts if r.get('returned_model')}),
                reference_values_read=False,accuracy_not_evaluated=True)


def gate():
    plan=i.load_plan(False);selection=read(OUT/'selection.json');ids=set(selection['pilot_ids'])
    cells=[c for c in plan['cells'] if c['qid'] in ids]
    if len(cells)!=80 or any(engine.state(c) not in ('ok','transport_failure') for c in cells):raise ValueError('All 80 pilot cells must terminate')
    rows=[read(PRIVATE/'responses'/f'{c["cell_id"]}.json') for c in cells]
    attempts=[read(p) for p in (PRIVATE/'attempts').glob('*.json')]
    result=pilot_summary(rows,attempts,selection,read(PRIVATE/'budget_ledger.json'))
    i.save(OUT/'pilot_gate.json',result)
    lines=['# vsi_reason_pilot_v1 定价试跑','',
        '20题，每类5题，共80格；均计入265题正式结果。没有读取参考答案或计算正确率。',
        f'任务加权整轮预计¥{result["projected_total_cny"]}；门槛¥27；是否通过：{result["passed"]}。',
        f'试跑已知usage估价¥{result["pilot_known_cny"]:.6f}；未知预留¥{result["pilot_unknown_cny"]:.6f}；总上限¥30。','',
        '| 条件 | 平均输入token | 平均输出token | 平均思考token | 平均回答token | 解析失败/截断并集 |',
        '|---|---:|---:|---:|---:|---:|']
    for c,r in result['conditions'].items():lines.append(f'| {c} | {r["mean_prompt_tokens"]} | {r["mean_completion_tokens"]} | {r["mean_reasoning_tokens"]} | {r["mean_answer_tokens"]} | {result["invalid"][c]["invalid_or_truncated"]}/20 |')
    lines+=['','已发生试跑费用只计一次；剩余各型题数乘该型条件试跑每格全部attempt已知费用，另保留失败未知费用。思考token包含在输出token，不重复收费。',
             '返回model：'+', '.join(result['returned_models']),
             'TH和THL分别要求解析失败或截断并集≤10%；未修改原提示或从reasoning_content提取答案。',
             '价格来源：https://help.aliyun.com/zh/model-studio/qwen3-6-plus （北京输入¥2/百万、输出¥12/百万）。']
    i.text(OUT/'PILOT.md','\n'.join(lines)+'\n')
    return result


def stop_handler(signum,frame):
    if active_client:active_client.halt('signal_'+str(signum));print('Stop dispatch; drain and checkpoint.',flush=True)
    else:raise SystemExit(128+signum)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,stop_handler);signal.signal(signal.SIGINT,stop_handler)
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=('pilot','remaining','gate'))
    parser.add_argument('--max-questions',type=int,default=25);args=parser.parse_args()
    sys.addaudithook(InferenceGuard())
    if args.stage=='gate':raise SystemExit(0 if gate()['passed'] else 3)
    result=run(args.stage,args.max_questions)
    raise SystemExit(2 if result.get('stop_reason') else 0)
