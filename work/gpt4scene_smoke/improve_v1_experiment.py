#!/usr/bin/env python3
"""Development-only prompt selection, frozen final evaluation. All outputs isolated."""
import argparse,base64,collections,concurrent.futures,hashlib,json,random,re,statistics,sys,threading,time
from pathlib import Path
import requests
import baseline_v1 as b
from improve_v1_prepare import OUT,ROOT,BASE,FINALBASE,read,sha,write,normq
from improve_v1_rules import classify,postprocess,question_only
GEN=dict(model='qwen3-vl-plus',temperature=0,top_p=1,enable_thinking=False,max_tokens=256)
def freeze_pool():
 assert not (OUT/'fewshot_pool.json').exists()
 train=read(OUT/'metadata/ScanQA_v1.0_train.json');val=read(ROOT/'data/annotation/scanqa_val.json');valscenes={x['scene_id'] for x in val};valtext={normq(x['prompt']) for x in val};gg=collections.defaultdict(list);rejected=collections.Counter()
 for x in train:
  if x['scene_id'] in valscenes:rejected['val_scene']+=1;continue
  if normq(x['question']) in valtext:rejected['val_question_text']+=1;continue
  t=classify(x['question']);refs=x.get('answers',[]);answer=refs[0].strip().rstrip('.') if refs else ''
  words=answer.split()
  if not answer or not 1<=len(words)<=8 or (t=='位置' and not 2<=len(words)<=6) or re.search(r'<OBJ|\b(?:object id|frame)\s*\d',answer,re.I):rejected['not_short_format']+=1;continue
  gg[t].append(dict(source='official ScanQA_v1.0_train.json',split='train',scene_id=x['scene_id'],qid=x['question_id'],question=question_only(x['question']),answer=answer,references=refs,question_type=t))
 rng=random.Random(0);pool=[];ordered=[]
 for t in sorted(gg):
  assert len(gg[t])>=20,(t,len(gg[t]));picked=rng.sample(sorted(gg[t],key=lambda x:(x['scene_id'],x['qid'])),20);pool.extend(picked)
  local=random.Random(0);local.shuffle(picked);ordered.extend(picked)
 write(OUT/'fewshot_pool.json',pool);write(OUT/'fewshot_order.json',ordered)
 write(OUT/'fewshot_manifest.json',dict(seed=0,source=read(OUT/'metadata/train_source.json'),raw_training_records=len(train),raw_training_scenes=len({x['scene_id'] for x in train}),eligible_by_type={k:len(v) for k,v in gg.items()},pool_by_type=dict(collections.Counter(x['question_type'] for x in pool)),pool_sha256=sha(OUT/'fewshot_pool.json'),order_sha256=sha(OUT/'fewshot_order.json'),training_sha256=sha(OUT/'metadata/ScanQA_v1.0_train.json'),val_scene_overlap=0,val_question_text_overlap=0,rejections=rejected,answer_choice='first official reference, trim terminal period only; 1..8 words, location2..6; training only'))
 (OUT/'fewshot_source.md').write_text('''# Few-shot训练来源

本地最初无ScanQA训练标注。作者GPT4Scene-All提供493,594,060字节的多任务训练对话文件，前256KB确认混有ScanQA式QA及SQA3D式第一人称情境，单条未带任务来源字段，因此不靠问句猜其数据集归属。

改用[ScanQA官方数据准备页](https://github.com/ATR-DBI/ScanQA/blob/main/docs/dataset.md)指向的公开Drive中ScanQA_v1.0_train.json（5,388,753字节、25,563条）。下载URL、状态及原始文件在metadata/保存。未下载训练图片。候选池按新题型各20条、种子0，基准每类取固定顺序前2条；额外轮次只能改变前缀长度1或3，不用val示例。

训练场景与全部val场景不交叉，并额外排除与val问句规范化后相同的训练题。此为可见标注层面的检查；API预训练污染未知。候选答案保留官方首条参考，仅去末尾句点，不凭开发/测试结果改写。
''')
def examples(n):
 pool=read(OUT/'fewshot_order.json');return [x for t in sorted({x['question_type'] for x in pool}) for x in [p for p in pool if p['question_type']==t][:n]]
def make_prompt(case,spec):
 original=b.prompt(case,'P')
 if spec.get('shots',0)==0:return original
 ex=examples(spec['shots']);block='The following are text-only answer-format examples from unrelated training scenes. They provide no evidence about the images in this question. Do not copy their scene facts.\n'
 block+='\n'.join('Q: '+x['question']+'\nA: '+x['answer'] for x in ex)
 if spec.get('type_hint'):
  if classify(case['prompt'])=='位置':block+='\nFor this location question, describe the location using nearby objects or directions within the room, usually in 2 to 6 English words.'
  else:block+='\nKeep the answer short. Refer to objects by their names rather than object IDs.'
 return block+'\nNow answer only the current question based on its scene images.\n'+original
def initial_specs():
 return dict(P0=dict(shots=0,type_hint=False,input='P'),S2=dict(shots=2,type_hint=False,input='P'),S3=dict(shots=2,type_hint=True,input='P'),no_bev=dict(shots=0,type_hint=False,input='no_bev'),frames16=dict(shots=0,type_hint=False,input='frames16'),frames8=dict(shots=0,type_hint=False,input='frames8'),res384=dict(shots=0,type_hint=False,input='res384'))
def cell(stage,name,spec,case,images):
 return dict(cell_id=f"{stage}_{name}_{case['scene_id']}_{case['qid']}",stage=stage,config=name,scene_id=case['scene_id'],qid=case['qid'],question_type=classify(case['prompt']),prompt=make_prompt(case,spec),images=images,generation=GEN)
def freeze_dev():
 assert not (OUT/'dev_request_plan.json').exists();rows=read(OUT/'dev_set.json');inputs={x['scene_id']:read(OUT/'ablation_inputs'/f"{x['scene_id']}.json") for x in rows};specs=initial_specs();jobs=[cell('dev',c,s,r,inputs[r['scene_id']][s['input']]) for c,s in specs.items() for r in rows];random.Random(0).shuffle(jobs)
 # Conservative maximum-output estimate includes both optional200-question rounds.
 units=dict(P0=9000,S2=9600,S3=9700,no_bev=8800,frames16=4800,frames8=2800,res384=5600,R1=9700,R2=10500,test=10500)
 estimate=sum(200*(units[c]+2560)/1e6 for c in specs)+200*(units['R1']+2560+units['R2']+2560)/1e6+500*(units['test']+2560)/1e6
 expected=1400*5500/1e6+400*7300/1e6+500*7300/1e6+2300*5*10/1e6
 data=dict(created_at=b.now(),initial_dev_calls=1400,optional_dev_calls_max=400,test_calls=500,total_calls_max=2300,estimated_expected_cny=expected,conservative_max_output_cny=estimate,budget_cny=30,allowed=estimate<=30,unit_input_tokens_upper=units,pricing='Beijing <=32K input1/output10 CNY per million; uncached nominal; actual billing unknown',historical_basis='baseline P max6497 tokens; upper bounds include rescaling buffer and10/15 example prompts',retries='max3 retries; exponential1,2,4; all attempt reservations included in30CNY guard; account failures circuit-break whole batch')
 write(OUT/'cost_estimate.json',data);(OUT/'cost_estimate.md').write_text(f"# 调用前dry run费用估算\n\n{b.now()}，尚无模型调用。固定开发200题×7种API条件=1400次（S1离线）；可选微调最多2×200=400次；最终测试500次一次。最多2300次。\n\n依据baseline_v1实测P最大输入6497token，按各条件加入余量及few-shot文本预算，输出全部按256上限计算：**¥{estimate:.4f}**，低于30元。按平均输入与短输出估计约¥{expected:.4f}（含两轮可选调整）。各条件输入上限见cost_estimate.json。未缓存标价输入1元/百万，输出10元/百万，来源https://help.aliyun.com/zh/model-studio/qwen3-vl-plus。真实扣费未知。重试不会假定免费；运行逐尝试预留token上限对应费用，累计到30元即停止。\n")
 selection=dict(primary='development strict normalized EM, common successful200-question intersection across candidates',tie_break=['official refined EM','official EM@1','fewer prompt-example tokens','prefer no postprocessing if still tied'],eligible=['P0','S1','S2_post','S3_post'],optional_trigger='best S2_post or S3_post beats P0 by >=5pp and exact paired McNemar p<=0.1',optional_rounds='if triggered, same hint policy with1 and3 examples/type; each200 dev calls; at most2 rounds; no test inputs/outcomes used',test='only final chosen prompt/input/postprocess, frozen hashes before500 calls; no test-driven changes')
 write(OUT/'selection_protocol.json',selection);write(OUT/'dev_request_plan.json',dict(created_at=b.now(),seed=0,specs=specs,cells=jobs,dev_set_sha256=sha(OUT/'dev_set.json'),fewshot_pool_sha256=sha(OUT/'fewshot_pool.json'),rules_sha256=sha(ROOT/'improve_v1_rules.py'),selection_protocol_sha256=sha(OUT/'selection_protocol.json')))
 protected={str(p.relative_to(ROOT)):sha(p) for p in ROOT.rglob('*') if p.is_file() and not p.is_relative_to(OUT) and p.name not in ['improve_v1_rules.py','test_improve_v1_rules.py','improve_v1_prepare.py','improve_v1_experiment.py','improve_v1_analysis.py']};write(OUT/'protected_files_sha256.json',protected)
 (OUT/'dev_request_plan.sha256').write_text(sha(OUT/'dev_request_plan.json')+'  dev_request_plan.json\n')
 print('cost gate',data['allowed'],'conservative',estimate,'calls',len(jobs),flush=True)
class Client:
 def __init__(self):
  assert read(OUT/'cost_estimate.json')['allowed'];self.stop=threading.Event();self.lock=threading.Lock();self.reserved=sum(read(p)['reserved_cost_cny'] for p in (OUT/'attempt_starts').glob('*.json'))
  cfg=b.run.load_config(ROOT/'.env.mainland');self.key=cfg.get('VLM_API_KEY') or cfg.get('DASHSCOPE_API_KEY');assert self.key
  self.endpoint=cfg.get('VLM_API_URL');assert self.endpoint==read(BASE/'request_plan.json')['endpoint']
 def request(self,c):
  cid=c['cell_id'];dest=OUT/'responses'/f'{cid}.json'
  if dest.exists():return read(dest)['status']
  if self.stop.is_set():return 'not_started'
  content=[{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(Path(p).read_bytes()).decode()}} for p in c['images']]+[{'type':'text','text':c['prompt']}]
  payload=dict(GEN,messages=[dict(role='user',content=content)]);raw=json.dumps(payload,ensure_ascii=False).encode();assert len(raw)<16*1024*1024
  req=dict(c,endpoint=self.endpoint,request_body_sha256=hashlib.sha256(raw).hexdigest(),request_bytes=len(raw),image_sha256=[sha(p) for p in c['images']],content_order='images then text')
  qp=OUT/'requests'/f'{cid}.json'
  if qp.exists():assert read(qp)==req
  else:write(qp,req)
  session=requests.Session();session.trust_env=False
  unit=read(OUT/'cost_estimate.json')['unit_input_tokens_upper'];name=c['config'];upper=unit['test'] if c['stage']=='test' else unit.get(name,10500);reserve=(upper+2560)/1e6
  for attempt in range(1,5):
   if self.stop.is_set():return 'not_started'
   ap=OUT/'attempts'/f'{cid}_{attempt}.json';sp=OUT/'attempt_starts'/f'{cid}_{attempt}.json'
   if ap.exists():continue
   if sp.exists():self.stop.set();raise RuntimeError('Prior dispatch has unknown completion; do not silently repeat')
   with self.lock:
    if self.reserved+reserve>30:self.stop.set();return 'budget_stopped'
    self.reserved+=reserve
   rec=dict(cell_id=cid,config=name,stage=c['stage'],scene_id=c['scene_id'],qid=c['qid'],attempt=attempt,started_at=b.now(),request_file=str(qp),reserved_cost_cny=reserve)
   write(sp,dict(rec,status='started',request_text=c['prompt'],image_paths=c['images'],raw_response=None,usage=None,http_status=None))
   start=time.perf_counter();retry=False
   try:
    response=session.post(self.endpoint,headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json'},data=raw,timeout=(20,180));rec.update(http_status=response.status_code,raw_response=response.text,latency_seconds=time.perf_counter()-start)
    try:body=response.json()
    except ValueError:body={}
    rec.update(response_json=body,usage=body.get('usage'))
    if response.status_code==200 and body.get('choices'):
     answer,usage,rid,finish=b.run.parse_response('qwen',body);rec.update(status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish);write(ap,rec);write(dest,dict(c,status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish,http_status=200,latency_seconds=rec['latency_seconds'],attempts=attempt,raw_response_file=str(ap),completed_at=b.now()));return 'ok'
    rec['status']='transport_failure';write(ap,rec);code=(body.get('error') or {}).get('code')
    if code in ['Arrearage','AccessDenied.Unpurchased']:self.stop.set();retry=False
    else:retry=response.status_code in [403,408,409,429,500,502,503,504]
   except requests.RequestException as exc:
    rec.update(status='transport_failure',http_status=None,raw_response=None,usage=None,error=type(exc).__name__+': '+str(exc),latency_seconds=time.perf_counter()-start);write(ap,rec);retry=True
   if not retry or attempt==4:write(dest,dict(c,status='transport_failure',answer=None,attempts=attempt,last_attempt_file=str(ap),completed_at=b.now()));return 'transport_failure'
   time.sleep(2**(attempt-1))
  return 'attempts_exhausted'
def execute(jobs,label,workers=12):
 client=Client();counts=collections.Counter()
 with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
  fs={pool.submit(client.request,c):c for c in jobs}
  for i,f in enumerate(concurrent.futures.as_completed(fs),1):
   try:status=f.result()
   except Exception as exc:status='runner_error';client.stop.set();write(OUT/'runner_errors'/f"{fs[f]['cell_id']}.json",dict(cell=fs[f],error=repr(exc)))
   counts[status]+=1
   if i%20==0 or i==len(jobs):print(label,i,len(jobs),dict(counts),'reserved',round(client.reserved,4),flush=True)
 write(OUT/f'{label}_run_status.json',dict(completed_at=b.now(),counts=counts,planned=len(jobs),reserved_cost_cny=client.reserved))
 if client.stop.is_set() or counts['runner_error']:raise RuntimeError('Stopped batch; preserve all records')
 return counts
def run_dev():execute(read(OUT/'dev_request_plan.json')['cells'],'dev')
def extra_round(name,spec):
 rows=read(OUT/'dev_set.json');inputs=read(OUT/'input_manifest.json');jobs=[cell('dev',name,spec,x,inputs[x['scene_id']]['P']) for x in rows];random.Random(0).shuffle(jobs);write(OUT/f'{name}_request_plan.json',dict(created_at=b.now(),spec=spec,cells=jobs,sha_dev=sha(OUT/'dev_set.json')));(OUT/f'{name}_request_plan.sha256').write_text(sha(OUT/f'{name}_request_plan.json')+'\n');execute(jobs,name)
def test(selected):
 assert not (OUT/'test_request_plan.json').exists(),'Never run the frozen test twice'
 # First access to test cases for candidate construction occurs after selection.
 cases=read(BASE/'eval_set.json');inputs=read(BASE/'input_manifest.json');spec=selected['spec'];jobs=[cell('test','final',spec,x,inputs[x['scene_id']]['P']) for x in cases];random.Random(0).shuffle(jobs)
 freeze=dict(created_at=b.now(),selected=selected,code_sha256={p.name:sha(p) for p in [ROOT/'improve_v1_rules.py',ROOT/'improve_v1_experiment.py',ROOT/'improve_v1_analysis.py']},fewshot_sha256=sha(OUT/'fewshot_pool.json'),dev_log_sha256=sha(OUT/'dev_log.md'),test_set_sha256=sha(BASE/'eval_set.json'),prompts={x['cell_id']:hashlib.sha256(x['prompt'].encode()).hexdigest() for x in jobs},cells=jobs)
 write(OUT/'test_request_plan.json',freeze);(OUT/'test_request_plan.sha256').write_text(sha(OUT/'test_request_plan.json')+'  test_request_plan.json\n');execute(jobs,'test')
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['pool','freeze','dev']);a=ap.parse_args();{'pool':freeze_pool,'freeze':freeze_dev,'dev':run_dev}[a.stage]()
