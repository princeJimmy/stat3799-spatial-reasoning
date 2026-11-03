#!/usr/bin/env python3
"""Continue the user-authorized frozen evaluation after recharge; never overwrite prior artifacts."""
import collections, concurrent.futures, csv, json, shutil, statistics, sys
from pathlib import Path
import baseline_v1_recovery_probe as r
b=r.b
BASE=r.BASE
OUT=r.OUT
FINAL=OUT/'final'
def successes():
    result={}
    for folder in [BASE/'responses',OUT/'responses']:
        for p in folder.glob('*.json'):
            item=b.read(p)
            if item['status']=='ok':result.setdefault(p.stem,(item,p))
    return result
def run(workers=12):
    client=r.Client();done=successes();counts=collections.Counter()
    for phase in ['main','repeat']:
        jobs=[c for c in client.plan['pending'] if (c['config']=='A_repeat')==(phase=='repeat') and c['cell_id'] not in done]
        if phase=='repeat':
            expected=[c['cell_id'] for c in b.read(BASE/'request_plan.json')['cells'] if c['config']!='A_repeat']
            if any(c not in successes() for c in expected):
                r.write(OUT/'run_status.json',dict(status='incomplete_main_no_repeat_started',counts=counts,completed_at=b.now()));return False
        print('phase',phase,'pending',len(jobs),flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            fs={pool.submit(client.request,c):c for c in jobs}
            for i,f in enumerate(concurrent.futures.as_completed(fs),1):
                try:status=f.result()
                except Exception as exc:
                    status='runner_error';client.stop.set();r.write(OUT/'runner_errors'/f"{fs[f]['cell_id']}.json",dict(cell=fs[f],error=repr(exc),time=b.now()))
                counts[status]+=1
                if i%10==0 or i==len(jobs):print('recovery',phase,i,len(jobs),dict(counts),'reserved',round(client.reserved,3),flush=True)
        done=successes()
        if client.stop.is_set():
            r.write(OUT/'run_status.json',dict(status='stopped',counts=counts,known_successful_cells=len(done),completed_at=b.now()));return False
    complete=len(successes())==1100
    r.write(OUT/'run_status.json',dict(status='complete' if complete else 'incomplete',counts=counts,known_successful_cells=len(successes()),completed_at=b.now(),reserved_cost_cny=client.reserved))
    return complete
def assemble():
    assert not FINAL.exists(),'Final outputs already exist; preserve them'
    done=successes();plan=b.read(BASE/'request_plan.json');assert len(done)==1100
    FINAL.mkdir(parents=True)
    for name in ['eval_set.json','repeat_subset.json','sampling_plan.json','sampling_plan.sha256','config_A.json','config_P.json','config_P.md','paper_reference.md','paper_closed_source_prompts.png','unmarked_frames.md','offline_scoring.md','offline_scoring_verified.json','input_manifest.json','input_image_metadata.json','frozen_hashes.json','frozen_hashes.sha256','analysis_plan.json','request_plan.json','request_plan.sha256','prior_files_sha256.json']:
        shutil.copy2(BASE/name,FINAL/name)
    # Keep original relative frozen-input paths valid without changing the actual image bytes.
    (FINAL/'inputs').symlink_to(BASE/'inputs',target_is_directory=True)
    shutil.copytree(BASE/'deps',FINAL/'deps')
    provenance=[]
    for cell in plan['cells']:
        cid=cell['cell_id'];item,source=done[cid]
        folder=source.parent.parent;request=folder/'requests'/f'{cid}.json'
        (FINAL/'responses').mkdir(exist_ok=True);(FINAL/'requests').mkdir(exist_ok=True)
        shutil.copy2(source,FINAL/'responses'/source.name);shutil.copy2(request,FINAL/'requests'/request.name)
        provenance.append(dict(cell_id=cid,response_source=str(source),request_source=str(request),source_batch='original' if folder==BASE else 'recovery',policy='first successful result, independent of answer content',source_sha256=b.sha(source)))
    for label,folder in [('original',BASE/'attempts'),('recovery',OUT/'attempts')]:
        (FINAL/'attempts').mkdir(exist_ok=True)
        for p in folder.glob('*.json'):
            item=b.read(p);item['source_batch']=label;item['source_file']=str(p)
            dest=FINAL/'attempts'/f'{p.stem}_{label}.json';dest.write_text(json.dumps(item,ensure_ascii=False,indent=2)+'\n')
    (FINAL/'result_provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+'\n')
    for name in ['interrupted_cells.json','interruption.json']:
        shutil.copy2(BASE/name,FINAL/('original_'+name))
    print('assembled',len(provenance),'cells',flush=True)
def score():
    # Import after routing output and dependency paths to the new final directory.
    b.OUT=FINAL
    import baseline_v1_score as s
    s.main()
    validate_and_supplement()
def validate_and_supplement():
    plan=b.read(FINAL/'request_plan.json');cells=plan['cells'];attempts=[b.read(p) for p in (FINAL/'attempts').glob('*.json')];records=[];errors=[]
    for c in cells:
        cid=c['cell_id'];response=b.read(FINAL/'responses'/f'{cid}.json');request=b.read(FINAL/'requests'/f'{cid}.json')
        assert response['status']=='ok'
        if request['prompt']!=c['prompt'] or request['images']!=c['images'] or request['generation']!=c['generation']:errors.append(cid+':request mismatch')
        aa=[a for a in attempts if a['cell_id']==cid]
        for batch in ['original','recovery']:
            if sum(a['source_batch']==batch for a in aa)>4:errors.append(cid+':batch retry cap exceeded')
        if not any(a['status']=='ok' and a.get('response_id')==response.get('response_id') for a in aa):errors.append(cid+':success attempt absent')
        records.append(dict(cell_id=cid,config=c['config'],scene_id=c['scene_id'],qid=c['qid'],question_type=c['question_type'],status='ok',answer=response['answer'],response_id=response.get('response_id'),response_source=response['raw_response_file'],attempts_by_batch=dict(collections.Counter(a['source_batch'] for a in aa))))
        if c['config']=='A_repeat':
            first=b.read(FINAL/'responses'/f"A_{c['scene_id']}_{c['qid']}.json")
            if first.get('response_id')==response.get('response_id'):errors.append(cid+':repeat reused response')
    protected=b.read(OUT/'protected_files_sha256.json');changed=[p for p,h in protected.items() if not (b.ROOT/p).exists() or b.sha(b.ROOT/p)!=h]
    frozen=[p for p,h in b.read(FINAL/'frozen_hashes.json').items() if b.sha(FINAL/p)!=h]
    for name,data in [('ledger.jsonl',records),('attempt_ledger.jsonl',attempts)]:
        with (FINAL/name).open('w') as f:
            for item in data:f.write(json.dumps(item,ensure_ascii=False)+'\n')
    countdiagnostics=[]
    for c in ['A','P','A_repeat']:
        rows=[x for x in b.read(FINAL/f'scores_{c}.json')['rows'] if x['question_type']=='计数']
        countdiagnostics.append(dict(config=c,n=len(rows),correct=sum(x['count_v2']['correct'] for x in rows),reference_strata=dict(collections.Counter(x['count_v2']['reference_stratum'] for x in rows)),answer_formats=dict(collections.Counter(x['count_v2']['answer_status'] for x in rows)),strict_em_correct_but_v2_invalid=sum(x['strict_em'] and x['count_v2']['answer_status']=='invalid_output' for x in rows)))
    b.write(FINAL/'count_diagnostics.json',countdiagnostics)
    annotations={(x['scene_id'],x['qid']):x for x in b.read(FINAL/'eval_set.json')};usage=[]
    for c in ['A','P','A_repeat']:
        for t in sorted({x['question_type'] for x in annotations.values()}):
            aa=[a for a in attempts if a['config']==c and annotations[a['scene_id'],a['qid']]['question_type']==t];uu=[a for a in aa if a.get('usage')]
            usage.append(dict(config=c,type=t,attempts=len(aa),usage_missing=len(aa)-len(uu),mean_input_tokens=statistics.mean(a['usage']['prompt_tokens'] for a in uu),mean_output_tokens=statistics.mean(a['usage']['completion_tokens'] for a in uu),mean_latency_seconds=statistics.mean(a['latency_seconds'] for a in aa)))
    with (FINAL/'usage_by_type.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(usage[0]));w.writeheader();w.writerows(usage)
    packet=b.read(FINAL/'human_review/blank_template.json');assert len(packet)==60
    assert all(all(v=='' for v in x['human_labels'].values()) and x['primary_label']=='' for x in packet)
    # packet() has a historical /baseline_v1/ path split. Generate a correct static index here.
    import html
    body=['<!doctype html><meta charset="utf-8"><title>完整P评测人工复核</title><style>body{font:16px system-ui;margin:24px}img{width:260px;margin:3px}article{border-bottom:1px solid #888;padding:20px 0}pre{white-space:pre-wrap}</style><h1>完整P评测：60条人工复核</h1><p>所有标签为空，请填写blank_template.json。点击图片查看实际输入原图。</p>']
    for x in packet:
        body.append('<article><h2>'+x['review_id']+' '+html.escape(x['scene_id'])+'</h2><p>'+html.escape(x['question'])+'</p><pre>参考：'+html.escape(json.dumps(x['references'],ensure_ascii=False))+'\n模型：'+html.escape(x['model_full_output'])+'</pre>')
        for p in x['input_image_paths']:
            uri=Path(p).as_uri();body.append('<a target="_blank" href="'+uri+'"><img loading="lazy" src="'+uri+'"></a>')
        body.append('<pre>待人工填写：'+html.escape(json.dumps(x['human_labels'],ensure_ascii=False))+'</pre></article>')
    (FINAL/'human_review/review.html').write_text(''.join(body))
    failure_counts=collections.Counter(a.get('http_status') for a in attempts if a['status']!='ok');new_fail=sum(a['status']!='ok' and a['source_batch']=='recovery' for a in attempts)
    extra='\n续跑与历史记录：原批次保留341条成功结果、58个终态失败单元及12个终态未落盘单元；充值后按原清单补齐，不重新抽样。此前失败均保留，最终每个配置/题目取首条成功结果，不根据答案选择。历史与续跑已落盘尝试共'+str(len(attempts))+'次，其中续跑失败尝试'+str(new_fail)+'次。原12个中断单元最后请求的服务端完成情况/计费仍未知；因此完整答案不等于实际账单完全核对。\n'
    extra+='\n计数v2按原函数对原始答案评分，只接受纯非负阿拉伯数字；英文数量词会被标invalid_output，和本次允许英文短答案的prompt存在格式口径差异。严格EM另做数字词统一。参考冲突及输出格式分布见count_diagnostics.json。\n'
    with (FINAL/'report.md').open('a') as f:f.write(extra)
    # Keep the one-page README compact while recording the completion provenance.
    with (FINAL/'README.md').open('a') as f:f.write('\n补充：保留原341条成功，充值后补齐759个单元。历史205次已记录失败尝试及12个原中断单元仍保留；后者账单未知。计数v2为纯数字格式口径，详见count_diagnostics.json。\n')
    validation=dict(checked_at=b.now(),complete=True,planned_cells=len(cells),successful_cells=len(records),counts=dict(collections.Counter(x['config'] for x in records)),frozen_hash_mismatches=frozen,request_errors=errors,protected_files=len(protected),protected_files_changed=changed,human_cases=len(packet),all_labels_blank=True,failed_attempts_by_http={str(k):v for k,v in failure_counts.items()},new_failed_attempts=new_fail,repeat_response_ids_independent=True,source_plan_sha256=b.sha(BASE/'request_plan.json'),merged_plan_sha256=b.sha(FINAL/'request_plan.json'))
    b.write(FINAL/'validation.json',validation);assert not errors and not frozen and not changed
    print('FINAL_VALIDATION',json.dumps(validation,ensure_ascii=False),flush=True)
if __name__=='__main__':
    if run():assemble();score()
