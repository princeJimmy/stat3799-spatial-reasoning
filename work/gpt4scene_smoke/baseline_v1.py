#!/usr/bin/env python3
"""Isolated, frozen ScanQA baseline. All writes confined to results/baseline_v1."""
import argparse, base64, collections, concurrent.futures, datetime, hashlib, io, json, math, os
from pathlib import Path
import random, sys, threading, time
import requests
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageOps
import run
from fetch_sample import Budget, RangeArchive, validate

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/baseline_v1'
META = ROOT / 'results/protocol_revision_v2/metadata_sources'
GEN = dict(model='qwen3-vl-plus', temperature=0, top_p=1, enable_thinking=False, max_tokens=256)
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def read(p): return json.loads(Path(p).read_text())
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p, obj):
    p=Path(p); assert p.is_relative_to(OUT); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n')
def md(name, text):
    OUT.mkdir(parents=True, exist_ok=True); (OUT/name).write_text(text)
def qtype(q):
    q=q.strip().lower()
    for start,t in [('how many','计数'),('what color','颜色'),('what colour','颜色'),('where','位置'),('which direction','方向'),('what','其他what/which'),('which','其他what/which')]:
        if q.startswith(start): return t
    return '其他问句'
def stratified(rows, n, minimum=10):
    groups=collections.defaultdict(list)
    for r in rows: groups[r['question_type']].append(r)
    # Constrained proportional allocation: floor n*p, impose minima, then largest residual.
    target={t:n*len(g)/len(rows) for t,g in groups.items()}
    alloc={t:max(minimum,math.floor(target[t])) for t in groups}
    if any(len(groups[t])<alloc[t] for t in groups): raise ValueError('Insufficient stratum capacity')
    while sum(alloc.values())>n:
        t=max((t for t in alloc if alloc[t]>minimum),key=lambda t:(alloc[t]-target[t],t));alloc[t]-=1
    while sum(alloc.values())<n:
        t=max((t for t in alloc if alloc[t]<len(groups[t])),key=lambda t:(target[t]-alloc[t],t));alloc[t]+=1
    rng=random.Random(0); result=[]
    for t in sorted(groups): result.extend(rng.sample(sorted(groups[t],key=lambda r:(r['scene_id'],str(r['qid']))),alloc[t]))
    return sorted(result,key=lambda r:(r['scene_id'],str(r['qid']))),alloc
def freeze():
    if (OUT/'eval_set.json').exists(): raise RuntimeError('Frozen set already exists; do not overwrite')
    OUT.mkdir(parents=True,exist_ok=True)
    snapshot={str(p.relative_to(ROOT)):sha(p) for p in ROOT.rglob('*') if p.is_file() and not p.is_relative_to(OUT)}
    write(OUT/'prior_files_sha256.json',snapshot)
    old=read(ROOT/'analysis/audit_cell_index.json'); excluded=sorted({r['scene_id'] for r in old})
    assert len(excluded)==23
    allrows=read(ROOT/'data/annotation/scanqa_val.json')
    rows=[dict(r,question_type=qtype(r['prompt'])) for r in allrows if r['scene_id'] not in excluded]
    selected,allocation=stratified(rows,500); repeat,repalloc=stratified(selected,100)
    write(OUT/'eval_set.json',selected); write(OUT/'repeat_subset.json',repeat)
    plan=dict(created_at=now(),seed=0,dataset='ScanQA',split='val',excluded_scenes=excluded,
              eligible_n=len(rows),eligible_scenes=len({r['scene_id'] for r in rows}),
              eligible_type_counts=dict(collections.Counter(r['question_type'] for r in rows)),
              eval_counts=allocation,repeat_counts=repalloc,eval_scenes=len({r['scene_id'] for r in selected}),
              repeat_scenes=len({r['scene_id'] for r in repeat}),generation=GEN,
              eval_set_sha256=sha(OUT/'eval_set.json'),repeat_subset_sha256=sha(OUT/'repeat_subset.json'),
              annotation_sha256=sha(ROOT/'data/annotation/scanqa_val.json'),
              frame_manifest_sha256=sha(ROOT/'data/annotation/selected_images_mark_3D_val_32.json'),
              protocol='A500, P500, A_repeat100; independent requests; no response cache reuse; max 3 retries (4 attempts), delays 1,2,4 seconds; all attempts retained',
              allocation_method='floor(n*p), minimum10, adjust largest residual; sorted stable ties; Python random.Random(0)',
              question_type_rule='prior audit prefix rule; no nonempty direction stratum in eligible val')
    write(OUT/'sampling_plan.json',plan)
    md('sampling_plan.sha256',sha(OUT/'sampling_plan.json')+'  sampling_plan.json\n')
    estimate()
    print(json.dumps(plan,ensure_ascii=False),flush=True)
def estimate():
    # Historical A has about 621-776 tokens/request. Full 1296x968 single images used 1202 visual tokens.
    # Conservatively use half the full-resolution visual tokens despite area ratio0.156.
    a_in=900; p_in=33*1202*0.5+500; out=64
    nominal=(600*a_in+500*p_in+1100*out*10)/1e6
    maxout=(600*a_in+500*p_in+1100*256*10)/1e6
    # Pixel-scaled expectation (historical measured image tokens, no unverified tokenizer claim).
    expected_p=33*1202*(512/1296)**2+500
    expected=(600*800+500*expected_p+1100*40*10)/1e6
    data=dict(created_at=now(),model_calls=1100,expected_cny=expected,conservative_cny=nominal,
              max_output_conservative_cny=maxout,threshold_cny=30,allowed=maxout<=30,
              A_input_per_call=a_in,P_input_per_call_conservative=p_in,output_assumed=out,max_output=256,
              price_source='https://help.aliyun.com/zh/model-studio/qwen3-vl-plus',
              historical_sources=['results/paired10/comparison.json','analysis/04_cost.md','analysis/04_call_costs.csv'],
              note='Uncached list price estimate, not actual billing. Full-resolution1202 visual token proxy overestimates512px P. Retries not assumed free; runtime guard reserves each attempt and stops at30CNY. Transport cost without usage remains unknown.')
    write(OUT/'cost_estimate.json',data)
    md('cost_estimate.md',f'''# Dry run费用估算（模型调用前）

时间：{now()}；1100个计划请求：A500、P500、A独立重复100。此步骤没有调用模型。

历史依据：paired10 A平均621.1输入token，后续20题A约774–776；完整1296×968单图实测1202视觉token（详见原analysis/04_cost.md及历史response usage）。

预计：A按800输入、P将单张1202视觉token按(512/1296)²缩放并加500文本开销，输出40，合计约 **¥{expected:.3f}**。这是经验估计，非服务端精确分词。

保守估计：A900输入；P33张均按未缩放1202视觉token的一半加500文本（面积缩放比例其实约0.156），即{p_in}输入/题，按32K以内档1元/百万输入、10元/百万输出；输出64，合计 **¥{nominal:.3f}**。全部输出256token的更保守值 **¥{maxout:.3f}**，低于30元。

[北京模型标价](https://help.aliyun.com/zh/model-studio/qwen3-vl-plus)：输入≤32K为1元/百万、输出10元/百万；32K–128K为1.5/15。未计缓存折扣、赠送额度；实际账单未知。最多3次指数退避重试，所有请求保留记录；不能假定重试免费。运行按保守逐请求预算预留，达到30元停止；无usage链路失败的账单无法核对，单列未知。
''')
def config(which):
    return dict(GEN,config=which,frame_count=8 if which=='A' else 32,
                frame_cell=256 if which=='A' else None,long_edge=None if which=='A' else 512,
                bev=which=='P',montage=which=='A',resize='LANCZOS contain' if which=='A' else 'NEAREST long-edge512, matching upstream preprocess_image_nearest',
                image_order='single montage' if which=='A' else 'BEV then32frames thenquestion')
def assets(workers):
    plan=read(OUT/'sampling_plan.json'); assert sha(OUT/'eval_set.json')==plan['eval_set_sha256']
    rows=read(OUT/'eval_set.json'); manifest=read(ROOT/'data/annotation/selected_images_mark_3D_val_32.json')
    entries={e['name']:e for label in ('images_2D','images_3D') for e in read(META/f'{label}_zip_members.json')}
    paths=sorted({rel for s in {r['scene_id'] for r in rows} for rel in manifest[s]})
    missing=[p for p in paths if p.removeprefix('data/') not in entries]; assert not missing,missing
    def fetch(rel):
        dest=OUT/'assets'/rel; entry=entries[rel.removeprefix('data/')]
        if dest.exists(): validate(dest.read_bytes(),entry); return 'existing'
        errors=[]
        for attempt in range(4):
            source='https://hf-mirror.com/datasets/alexzyqi/GPT4Scene-All' if attempt%2 else 'https://huggingface.co/datasets/alexzyqi/GPT4Scene-All'
            label='images_3D' if 'images_3D/' in rel else 'images_2D'
            budget=Budget(2*1024*1024,4*1024*1024)
            try:
                arc=RangeArchive(label,budget,source); raw=arc.extract(entry); info=validate(raw,entry)
                dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(raw)
                write(OUT/'asset_logs'/f'{hashlib.sha256(rel.encode()).hexdigest()}.json',dict(path=rel,source=source,info=info,requests=budget.requests,errors=errors,sha256=sha(dest)))
                return 'downloaded'
            except Exception as exc:
                errors.append(dict(attempt=attempt+1,error=str(exc),requests=budget.requests))
                if attempt<3:time.sleep(2**attempt)
        write(OUT/'asset_logs'/f'{hashlib.sha256(rel.encode()).hexdigest()}.json',dict(path=rel,status='failed',errors=errors))
        return 'failed'
    counts=collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for i,res in enumerate(pool.map(fetch,paths),1):
            counts[res]+=1
            if i%32==0:print('assets',i,len(paths),dict(counts),flush=True)
    write(OUT/'asset_status.json',dict(total=len(paths),counts=counts,completed_at=now()))
    if counts['failed']:raise RuntimeError('Asset fetch failures; see logs')
    for scene in sorted({r['scene_id'] for r in rows}):
        full=manifest[scene]; picked=run.select_frames(full[1:],8); target=OUT/'inputs'/scene;target.mkdir(parents=True,exist_ok=True)
        mosaic=Image.new('RGB',(1024,556),'white');draw=ImageDraw.Draw(mosaic)
        for i,rel in enumerate(picked):
            with Image.open(OUT/'assets'/rel) as im:fitted=ImageOps.contain(im.convert('RGB'),(256,256),Image.Resampling.LANCZOS)
            x,y=i%4*256,i//4*278;draw.text((x+5,y+4),f'Frame {Path(rel).stem}',fill='black')
            mosaic.paste(fitted,(x+(256-fitted.width)//2,y+22+(256-fitted.height)//2))
        mosaic.save(target/'A_frames.jpg',quality=95)
        ppaths=[]
        for j,rel in enumerate(full):
            with Image.open(OUT/'assets'/rel) as im:
                im=im.convert('RGB');scale=min(1,512/max(im.size));im=im.resize((int(im.width*scale),int(im.height*scale)),Image.Resampling.NEAREST)
                dst=target/f'P_{j:02d}_{Path(rel).name}';im.save(dst,quality=95);ppaths.append(str(dst))
        write(target/'inputs.json',dict(scene_id=scene,A=[str(target/'A_frames.jpg')],P=ppaths,A_original_frames=picked,P_original_images=full))
    inputs={s:read(OUT/'inputs'/s/'inputs.json') for s in sorted({r['scene_id'] for r in rows})}
    write(OUT/'input_manifest.json',inputs)
    for which in ['A','P']:write(OUT/f'config_{which}.json',config(which))
    frozen={str(p.relative_to(OUT)):sha(p) for p in (OUT/'inputs').rglob('*') if p.is_file()}
    frozen.update({n:sha(OUT/n) for n in ['eval_set.json','repeat_subset.json','sampling_plan.json','config_A.json','config_P.json','input_manifest.json']})
    write(OUT/'frozen_hashes.json',frozen);md('frozen_hashes.sha256',sha(OUT/'frozen_hashes.json')+'  frozen_hashes.json\n')
    print('prepared',len(inputs),'scenes',flush=True)
def prompt(case,which):
    if which=='A':return 'The first image is a grid of local views of one indoor scene. Object IDs refer to the same objects across local views. Answer the question with only a short English word or phrase. Do not answer using an object ID.\nQuestion: '+case['prompt']
    return case['prompt']+' Answer in a short English word or phrase. Do not answer using an object ID.'
def execute(workers):
    assert read(OUT/'cost_estimate.json')['allowed']
    for rel,digest in read(OUT/'frozen_hashes.json').items():assert sha(OUT/rel)==digest,rel
    cfg=run.load_config(ROOT/'.env.mainland'); key=cfg.get('VLM_API_KEY') or cfg.get('DASHSCOPE_API_KEY');assert key
    endpoint=cfg.get('VLM_API_URL') or 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
    ep=urlsplit(endpoint)
    assert ep.scheme=='https' and (ep.hostname=='dashscope.aliyuncs.com' or ep.hostname.endswith('.cn-beijing.maas.aliyuncs.com'))
    if not endpoint.endswith('/chat/completions'): endpoint=endpoint.rstrip('/')+'/chat/completions'
    inputs=read(OUT/'input_manifest.json'); rows=read(OUT/'eval_set.json');repeat=read(OUT/'repeat_subset.json')
    jobs=[(c,r) for c in ['A','P'] for r in rows]
    rng=random.Random(0);rng.shuffle(jobs) # interleave A/P, then a separate repeat pass
    jobs += [('A_repeat',r) for r in repeat]
    public=[]
    for c,r in jobs:
        which=c.split('_')[0];public.append(dict(cell_id=f"{c}_{r['scene_id']}_{r['qid']}",config=c,scene_id=r['scene_id'],qid=r['qid'],question_type=r['question_type'],prompt=prompt(r,which),images=inputs[r['scene_id']][which],generation=GEN))
    if not (OUT/'request_plan.json').exists():write(OUT/'request_plan.json',dict(created_at=now(),seed=0,endpoint=endpoint,cells=public));md('request_plan.sha256',sha(OUT/'request_plan.json')+'  request_plan.json\n')
    else:assert read(OUT/'request_plan.json')['cells']==public
    budgetlock=threading.Lock(); reserved=0.0
    # Reserve a conservative attempted-call cost, even when failures omit usage.
    for p in (OUT/'attempts').glob('*.json') if (OUT/'attempts').exists() else []:reserved+=read(p).get('reserved_cost_cny',0)
    def job(cell):
        nonlocal reserved
        dest=OUT/'responses'/f"{cell['cell_id']}.json"
        if dest.exists():return read(dest)['status']
        which=cell['config'].split('_')[0]; texts=cell['prompt'];imgpaths=cell['images']
        content=[{'type':'text','text':texts}]+[{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(Path(p).read_bytes()).decode()}} for p in imgpaths]
        if which=='P':content=content[1:]+content[:1]
        payload=dict(GEN,messages=[dict(role='user',content=content)])
        rawpayload=json.dumps(payload,ensure_ascii=False).encode();assert len(rawpayload)<16*1024*1024
        requestlog=dict(cell,endpoint=endpoint,request_body_sha256=hashlib.sha256(rawpayload).hexdigest(),request_bytes=len(rawpayload),image_sha256=[sha(p) for p in imgpaths],content_order='text thenimage' if which=='A' else 'images thentext')
        write(OUT/'requests'/f"{cell['cell_id']}.json",requestlog)
        attempt_cost=0.005 if which=='A' else 0.025
        session=requests.Session();session.trust_env=False
        for attempt in range(1,5):
            ap=OUT/'attempts'/f"{cell['cell_id']}_{attempt}.json"
            if ap.exists():continue
            with budgetlock:
                if reserved+attempt_cost>30: return 'budget_stopped'
                reserved+=attempt_cost
            start=time.perf_counter(); rec=dict(cell_id=cell['cell_id'],config=cell['config'],scene_id=cell['scene_id'],qid=cell['qid'],attempt=attempt,started_at=now(),request_file=str(OUT/'requests'/f"{cell['cell_id']}.json"),reserved_cost_cny=attempt_cost)
            try:
                response=session.post(endpoint,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},data=rawpayload,timeout=(20,180))
                rec.update(http_status=response.status_code,raw_response=response.text,latency_seconds=time.perf_counter()-start,response_headers={k:v for k,v in response.headers.items() if k.lower() in ['x-request-id','date','content-type']})
                try:body=response.json()
                except ValueError:body={}
                rec['usage']=body.get('usage');rec['response_json']=body
                if response.status_code==200 and body.get('choices'):
                    answer,usage,rid,finish=run.parse_response('qwen',body)
                    rec.update(status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish);write(ap,rec)
                    write(dest,dict(cell,status='ok',answer=answer,usage=usage,response_id=rid,finish_reason=finish,http_status=200,latency_seconds=rec['latency_seconds'],attempts=attempt,raw_response_file=str(ap),completed_at=now()));return 'ok'
                rec['status']='transport_failure';write(ap,rec)
                retry=response.status_code in [403,408,409,429,500,502,503,504]
            except requests.RequestException as exc:
                rec.update(status='transport_failure',http_status=None,raw_response=None,usage=None,error=type(exc).__name__+': '+str(exc),latency_seconds=time.perf_counter()-start);write(ap,rec);retry=True
            if not retry or attempt==4:
                write(dest,dict(cell,status='transport_failure',answer=None,attempts=attempt,last_attempt_file=str(ap),completed_at=now()));return 'transport_failure'
            time.sleep(2**(attempt-1))
        return 'unfinished_prior_attempts'
    counts=collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(job,c):c for c in public}
        for i,f in enumerate(concurrent.futures.as_completed(futures),1):
            try:res=f.result()
            except Exception as exc:res='runner_error';write(OUT/'runner_errors'/f"{futures[f]['cell_id']}.json",dict(cell=futures[f],error=repr(exc)))
            counts[res]+=1
            if i%10==0:print('inference',i,len(public),dict(counts),'reserved',round(reserved,3),flush=True)
    write(OUT/'run_status.json',dict(completed_at=now(),counts=counts,total=len(public),reserved_cost_cny=reserved))
def check():
    snapshot=read(OUT/'prior_files_sha256.json');changed=[p for p,h in snapshot.items() if not (ROOT/p).exists() or sha(ROOT/p)!=h]
    write(OUT/'preservation_check.json',dict(checked_at=now(),prior_files=len(snapshot),changed=changed));print('preservation',len(snapshot),'changed',len(changed))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['freeze','assets','run','check']);ap.add_argument('--workers',type=int,default=8);a=ap.parse_args()
    {'freeze':freeze,'assets':lambda:assets(a.workers),'run':lambda:execute(a.workers),'check':check}[a.stage]()
