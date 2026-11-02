#!/usr/bin/env python3
"""Verify frozen inputs/log coverage; write new ledgers and count-format facts."""
import argparse, collections, csv, hashlib, json
from pathlib import Path
import statistics
import baseline_v1 as b

def main(allow_incomplete=False):
    plan=b.read(b.OUT/'request_plan.json'); cells=plan['cells']; ledger=[]; attempts=[]; missing=[]; bad=[]
    for c in cells:
        cid=c['cell_id'];rp=b.OUT/'responses'/f'{cid}.json';qp=b.OUT/'requests'/f'{cid}.json'
        response=b.read(rp) if rp.exists() else None; request=b.read(qp) if qp.exists() else None
        aa=[b.read(p) for p in sorted((b.OUT/'attempts').glob(cid+'_*.json'))]
        if response is None:missing.append(cid)
        if response and response['status']=='ok' and not any(a['status']=='ok' for a in aa):bad.append(cid+':success_without_attempt')
        if len(aa)>4:bad.append(cid+':too_many_attempts')
        if request:
            if request['prompt']!=c['prompt'] or request['images']!=c['images']:bad.append(cid+':request_changed')
            for p,h in zip(request['images'],request['image_sha256']):
                if b.sha(p)!=h:bad.append(cid+':image_changed')
        for a in aa:
            attempts.append(dict(a,request_text=c['prompt'],image_paths=c['images'],generation=c['generation']))
        ledger.append(dict(cell_id=cid,config=c['config'],scene_id=c['scene_id'],qid=c['qid'],question_type=c['question_type'],status=response['status'] if response else 'constructed_without_terminal' if qp.exists() else 'not_started',request_path=str(qp) if qp.exists() else None,response_path=str(rp) if rp.exists() else None,request_sha256=b.sha(qp) if qp.exists() else None,response_sha256=b.sha(rp) if rp.exists() else None,attempts=len(aa),http_statuses=[a.get('http_status') for a in aa],usage=response.get('usage') if response else None,answer=response.get('answer') if response else None))
    for filename,rows in [('ledger.jsonl',ledger),('attempt_ledger.jsonl',attempts)]:
        with (b.OUT/filename).open('w') as f:
            for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    # A_repeat must always be a new request, not a reused successful result.
    responses={(r['config'],r['scene_id'],r['qid']):r for r in ledger}
    for r in ledger:
        if r['config']=='A_repeat' and r['status']=='ok':
            a=responses.get(('A',r['scene_id'],r['qid']))
            rr=b.read(r['response_path']);ar=b.read(a['response_path']) if a and a['response_path'] else {}
            if not r['attempts'] or rr.get('response_id')==ar.get('response_id'):bad.append(r['cell_id']+':repeat_not_independent')
    frozen_bad=[p for p,h in b.read(b.OUT/'frozen_hashes.json').items() if b.sha(b.OUT/p)!=h]
    counts=[]
    for c in ['A','P','A_repeat']:
        p=b.OUT/f'scores_{c}.json'
        if not p.exists():continue
        rows=[r for r in b.read(p)['rows'] if r['question_type']=='计数'];strata=collections.Counter(r['count_v2']['reference_stratum'] for r in rows);formats=collections.Counter(r['count_v2']['answer_status'] for r in rows)
        counts.append(dict(config=c,n=len(rows),correct=sum(r['count_v2']['correct'] for r in rows),reference_strata=dict(strata),partial_reference_parse=sum(r['count_v2']['partial_parse'] for r in rows),answer_formats=dict(formats),strict_em_correct_but_v2_invalid=sum(r['strict_em'] and r['count_v2']['answer_status']=='invalid_output' for r in rows)))
    b.write(b.OUT/'count_diagnostics.json',counts)
    countmd='# 计数v2口径核验\n\n计数v2原模块只接受纯非负阿拉伯数字输出；英文数字词或带物体名的短语属于invalid_output。本轮A/P短答案prompt允许英文词，因此v2同时反映数字格式约束；不把原输出先转数字再评分。严格EM另有统一数字/英文数字词规范化，两者应分开解读。参考的冲突/无显式数量保留，不经人工选择有利答案。\n\n'
    for r in counts:countmd+='- '+json.dumps(r,ensure_ascii=False)+'\n'
    b.md('count_diagnostics.md',countmd)
    annotations={(r['scene_id'],r['qid']):r for r in b.read(b.OUT/'eval_set.json')};costrows=[]
    for c in ['A','P','A_repeat']:
        for t in sorted({r['question_type'] for r in annotations.values()}):
            aa=[a for a in attempts if a['config']==c and annotations[(a['scene_id'],a['qid'])]['question_type']==t]
            uu=[a for a in aa if a.get('usage')]
            if not aa:continue
            costrows.append(dict(config=c,question_type=t,attempts=len(aa),usage_missing=len(aa)-len(uu),mean_input_tokens=statistics.mean(a['usage']['prompt_tokens'] for a in uu) if uu else None,mean_output_tokens=statistics.mean(a['usage']['completion_tokens'] for a in uu) if uu else None,mean_latency_seconds=statistics.mean(a['latency_seconds'] for a in aa)))
    b.write(b.OUT/'usage_by_type.json',costrows)
    with (b.OUT/'usage_by_type.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(costrows[0]));w.writeheader();w.writerows(costrows)
    human=b.read(b.OUT/'human_review/blank_template.json');assert all(all(v=='' for v in r['human_labels'].values()) and r['primary_label']=='' for r in human)
    for r in human:assert all(Path(p).is_file() for p in r['input_image_paths'])
    check=dict(checked_at=b.now(),planned_cells=len(cells),terminal_cells=sum(r['response_path'] is not None for r in ledger),status_counts=dict(collections.Counter(r['status'] for r in ledger)),attempts=len(attempts),missing_cells=missing,log_errors=bad,frozen_hash_mismatches=frozen_bad,human_review_cases=len(human),all_human_labels_blank=True,runner_sha256=b.sha(b.ROOT/'baseline_v1.py'),scorer_sha256=b.sha(b.ROOT/'baseline_v1_score.py'),finalizer_sha256=b.sha(Path(__file__)),ledger_sha256=b.sha(b.OUT/'ledger.jsonl'),attempt_ledger_sha256=b.sha(b.OUT/'attempt_ledger.jsonl'))
    check['complete']=not missing and all(r['status']=='ok' for r in ledger)
    check['incomplete_run_explicitly_allowed']=allow_incomplete
    b.write(b.OUT/'validation.json',check);b.check();print(json.dumps(check,ensure_ascii=False))
    assert (allow_incomplete or not missing) and not bad and not frozen_bad
    report=b.OUT/'report.md';old=report.read_text();marker='\n## 计数指标补充核验\n'
    if marker in old:old=old.split(marker)[0]
    report.write_text(old+marker+'\n'+countmd.split('\n',2)[2]+'\n逐计划单元与每次请求的汇总账本见ledger.jsonl、attempt_ledger.jsonl；完整性及哈希检查见validation.json。分题型平均输入/输出token及延迟见usage_by_type.csv。\n')

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--allow-incomplete',action='store_true');args=ap.parse_args();main(args.allow_incomplete)
