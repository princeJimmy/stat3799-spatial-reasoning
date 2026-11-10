"""Reference access only after immutable method/tool freeze and complete run closure."""
from collections import Counter
import numpy as np
import math
import statistics

import vsi_metric_confirm_v2_inputs as i
import vsi_metric_confirm_v2_runtime as r
import vsi_v1_scoring as scoring
from vsi_v1_analysis import inference, holm, mean, condition_summary

OUT=i.OUT
TASKS=i.TASKS
METHODS=('R','H','HYB','LARGEST')


def closed_records():
    closure=i.read(OUT/'RUN_CLOSED.json')
    if closure['reason']!='all_registered_phases_finished':raise ValueError('Formal run not closed; no reference access')
    i.verify_hashes(closure['record_hashes'])
    plans={s:i.load_plan(s,False) for s in ('pilot','test')}
    starts={p.name for p in (r.PRIVATE/'attempt_starts').glob('*.json')}
    attempts={p.name for p in (r.PRIVATE/'attempts').glob('*.json')}
    expected={c['cell_id'] for p in plans.values() for c in p['cells']}
    actual={p.stem for p in (r.PRIVATE/'responses').glob('*.json')}
    if starts!=attempts or actual!=expected:raise ValueError('Missing/extra or unsettled records')
    records={}
    for plan in plans.values():
        for c in plan['cells']:
            if r.engine.state(c) not in ('ok','transport_failure'):raise ValueError('Nonterminal cell')
            record=i.read(r.PRIVATE/'responses'/f'{c["cell_id"]}.json')
            if any(record[k]!=c[k] for k in ('cell_sha256','qid','scene_id','config')):raise ValueError('Response identity mismatch')
            if c['phase']!='pilot':records[(c['model_key'],c['arm'],c['qid'])]=record
    return records


def references(questions):
    import pyarrow.parquet as pq
    manifest=i.read(OUT/'analysis_manifest.json')
    i.verify_hashes({manifest['reference_path']:manifest['reference_sha256']})
    ids=sorted(questions)
    rows=pq.read_table(manifest['reference_path'],columns=['id','dataset','scene_name','question_type','ground_truth'],filters=[('id','in',ids)]).to_pylist()
    if len(rows)!=len(ids) or {x['id'] for x in rows}!=set(ids):raise ValueError('Wrong reference scope')
    for row in rows:
        q=questions[row['id']]
        if (row['dataset'],row['scene_name'],row['question_type'])!=('scannet',q['scene_name'],q['question_type']):raise ValueError('Reference identity mismatch')
    return {x['id']:x for x in rows}


def scored_row(q,record,answer,target,source):
    value=scoring.score(answer,q['question_type'],target)
    if not math.isfinite(value) or not 0<=value<=1:raise ValueError('Invalid official score')
    return dict(qid=q['id'],scene_id=q['scene_name'],question_type=q['question_type'],score=value,answer=answer,
         source=source,usage=record.get('usage'),latency_seconds=record.get('latency_seconds'),
         parse_valid=scoring.parsed_answer(answer,q['question_type'],q['options']) is not None)


def assemble(questions,tools,records,refs):
    scored={m+'_'+a:{} for m in i.MODELS for a in METHODS}; excluded=[]
    for qid,q in questions.items():
        for model in i.MODELS:
            base=records[model,'R',qid]
            if base['status']!='ok':
                excluded.append(dict(model=model,qid=qid,arm='R',status=base['status'],dependent_hybrid_excluded=True))
                continue
            raw=base.get('answer') or ''
            target=refs[qid]['ground_truth']
            scored[model+'_R'][qid]=scored_row(q,base,raw,target,'new_R_U32')
            if q['question_type'] not in TASKS:continue
            for method,version in (('HYB','V_unique'),('LARGEST','V_largest')):
                est=tools[qid]['estimates'][version]
                answer=i.metric.hybrid_answer(est,raw)
                scored[model+'_'+method][qid]=scored_row(q,base,answer,target,'tool_'+version if est['covered'] else 'reused_R_U32')
            if not tools[qid]['estimates']['V_unique']['covered']:
                scored[model+'_H'][qid]=dict(scored[model+'_R'][qid],source='reused_R_U32_uncovered')
            else:
                hint=records[model,'H',qid]
                if hint['status']!='ok':
                    excluded.append(dict(model=model,qid=qid,arm='H',status=hint['status']))
                else:scored[model+'_H'][qid]=scored_row(q,hint,hint.get('answer') or '',target,'new_R_U32_plus_H')
    return scored,excluded


def comparison(scored,base,other,ids,permutations=True):
    paired=sorted(set(ids)&set(scored[base])&set(scored[other]))
    out=inference([scored[other][q]['score']-scored[base][q]['score'] for q in paired],
                  [scored[base][q]['scene_id'] for q in paired],permutations=permutations)
    out.update(baseline=base,other=other,paired_ids=paired,
               baseline_mean=mean([scored[base][q]['score'] for q in paired]),other_mean=mean([scored[other][q]['score'] for q in paired]))
    return out


def usage_report():
    attempts=[i.read(p) for p in (r.PRIVATE/'attempts').glob('*.json')]
    good=[x for x in attempts if x['status']=='ok']
    ledger=i.read(r.PRIVATE/'budget_ledger.json')
    return dict(ledger=ledger,attempts=len(attempts),retries=sum(x['attempt']>1 for x in attempts),
        http_statuses=dict(Counter(str(x.get('http_status')) for x in attempts)),errors=dict(Counter(x.get('error_type') or x.get('error_code') or 'none' for x in attempts if x['status']!='ok')),
        returned_models=sorted({(x.get('response_json') or {}).get('model') for x in good}),
        prompt_tokens=sum((x.get('usage') or {}).get('prompt_tokens',0) for x in attempts),
        completion_tokens=sum((x.get('usage') or {}).get('completion_tokens',0) for x in attempts),
        non_stop_outputs=sum(x.get('finish_reason')!='stop' for x in good),
        mean_success_seconds=mean([x['latency_seconds'] for x in good]))


def fixed_effect(effects):
    """Inverse sample-variance-of-paired-mean weighting, fixed before new scores."""
    records=[]
    for label,deltas in effects:
        values=np.asarray(deltas,dtype=float)
        if len(values)<2:return dict(estimable=False,reason='fewer_than_two_pairs')
        variance=float(np.var(values,ddof=1)/len(values))
        if not math.isfinite(variance) or variance<=0:return dict(estimable=False,reason='nonpositive_sampling_variance')
        records.append(dict(study=label,n=len(values),effect=float(values.mean()),variance=variance,weight=1/variance))
    total=sum(x['weight'] for x in records)
    estimate=sum(x['weight']*x['effect'] for x in records)/total
    se=math.sqrt(1/total)
    return dict(estimable=True,estimate=estimate,se=se,ci95=[estimate-1.959963984540054*se,estimate+1.959963984540054*se],
                studies=[dict(x,normalized_weight=x['weight']/total) for x in records],confirmatory=False)


def analyze():
    records=closed_records()
    questions={q['id']:q for q in i.read(i.LOCAL/'questions.json')['test']}
    tools={x['qid']:x for x in i.read(OUT/'tool_answers.json')}
    refs=references(questions)
    scored,excluded=assemble(questions,tools,records,refs)
    subsets={task:{q for q,row in questions.items() if row['question_type']==task} for task in TASKS}
    specs=[('H1','q36',TASKS[0],'HYB'),('H2','q36',TASKS[1],'HYB'),('H3','q36',TASKS[0],'H')]
    hypotheses={h:dict(comparison(scored,m+'_R',m+'_'+arm,subsets[t]),model=m,task=t,method=arm) for h,m,t,arm in specs}
    adjusted=holm([h['p'] if h['p'] is not None else 1. for h in hypotheses.values()])
    for h,p in zip(hypotheses.values(),adjusted,strict=True):h.update(p_holm=p,reject_two_sided=p<.05,positive_gain_supported=p<.05 and h['difference'] is not None and h['difference']>0)
    summaries={};coverage={};secondary={}
    for task,ids in subsets.items():
        coverage[task]={v:dict(covered=sum(tools[q]['estimates'][v]['covered'] for q in ids),total=len(ids),rate=sum(tools[q]['estimates'][v]['covered'] for q in ids)/len(ids)) for v in i.metric.VERSIONS}
        for model in i.MODELS:
            for arm in METHODS:
                summaries[model+'_'+task+'_'+arm]=dict(model=model,task=task,method=arm,**condition_summary({q:row for q,row in scored[model+'_'+arm].items() if q in ids}))
            secondary[model+'_'+task+'_largest']=comparison(scored,model+'_R',model+'_LARGEST',ids,False)
            secondary[model+'_'+task+'_hybrid_minus_hint']=comparison(scored,model+'_H',model+'_HYB',ids,False)
    for n,task,arm in [('S1',TASKS[0],'HYB'),('S2',TASKS[1],'HYB'),('S3',TASKS[0],'H')]:
        secondary[n]=dict(comparison(scored,'q3_R','q3_'+arm,subsets[task],False),model='q3',task=task,method=arm)
    prior=i.read(i.prior.OUT/'paired_scores.json')
    merged={}
    for name,h in hypotheses.items():
        task=h['task'];arm=h['method']
        oldids=sorted(q for q,x in prior['q36_R'].items() if x['question_type']==task and q in prior['q36_'+arm])
        newids=h['paired_ids']
        if set(map(str,newids))&set(oldids):raise ValueError('Study ID overlap in meta analysis')
        old_delta=[prior['q36_'+arm][q]['score']-prior['q36_R'][q]['score'] for q in oldids]
        new_delta=[scored['q36_'+arm][q]['score']-scored['q36_R'][q]['score'] for q in newids]
        merged[name]=dict(fixed_effect([('confirm_v1',old_delta),('confirm_v2',new_delta)]),task=task,method=arm,
                         prior_hypothesis={'H1':'H1','H2':'H3','H3':'H5'}[name])
    result=dict(hypotheses=hypotheses,metric_summaries=summaries,coverage=coverage,secondary=secondary,
                fixed_effect_combined=merged,usage=usage_report(),excluded_count=len(excluded),
                freeze_sha256=i.sha(OUT/'freeze.json'),tool_answers_sha256=i.sha(OUT/'tool_answers.json'))
    i.save(OUT/'paired_scores.json',scored);i.save(OUT/'exclusions.json',excluded);i.save(OUT/'scores.json',result)
    report(result)
    return result


def fmt(x):return 'NA' if x is None else f'{100*x:.2f}'
def ci(x):return 'NA' if x is None else '['+', '.join(fmt(v) for v in x)+']'


def report(s):
    names={'R':'R_U32','H':'R_U32+H','HYB':'HYB(V_unique)','LARGEST':'HYB(V_largest)'}
    tasks={TASKS[0]:'距离',TASKS[1]:'面积'}
    selection=i.read(OUT/'selection.json')
    lines=['# vsi_metric_confirm_v2：新扫描场景确认','',
        f'40个候选扫描中{selection["selected_scenes"]}个含目标题，共{selection["selected_questions"]}题。分数为0–100，差值为分数点；q3=qwen3-vl-plus，q36=qwen3.6-plus-2026-04-02。','',
        '| 模型 | 题型 | 方法 | 有效题数 | MRA |','|---|---|---|---:|---:|']
    for model in ('q36','q3'):
        for task in TASKS:
            for arm in ('R','H','HYB'):
                row=s['metric_summaries'][model+'_'+task+'_'+arm]
                lines.append(f'| {model} | {tasks[task]} | {names[arm]} | {row["n"]} | {fmt(row["micro_score"])} |')
    lines+=['','| 假设（均为q36） | 对比 | n | 差值 | 逐题95% CI | Holm p（3项） | 场景聚类95% CI |','|---|---|---:|---:|---|---:|---|']
    for name,h in s['hypotheses'].items():
        lines.append(f'| {name} | {tasks[h["task"]]} {names[h["method"]]} − R_U32 | {h["n"]} | {fmt(h["difference"])} | {ci(h["ci95"])} | {h["p_holm"]:.6f} | {ci(h["scene_ci95"])} |')
    h=s['hypotheses']['H1']
    lines+=['',f'主假设H1：{"支持正向改善" if h["positive_gain_supported"] else "未支持正向改善"}。只按本轮3项Holm校正判断；CI未作多重比较调整，未显著不等于等效。','',
        '| q3次要对比 | 差值 | 逐题95% CI | 场景聚类95% CI |','|---|---:|---|---|']
    for name in ('S1','S2','S3'):
        x=s['secondary'][name];lines.append(f'| {tasks[x["task"]]} {names[x["method"]]} − R_U32 | {fmt(x["difference"])} | {ci(x["ci95"])} | {ci(x["scene_ci95"])} |')
    lines+=['','| V_largest次要分析 | 差值 | 逐题95% CI | 场景聚类95% CI |','|---|---:|---|---|']
    for m in i.MODELS:
        for t in TASKS:
            x=s['secondary'][m+'_'+t+'_largest'];lines.append(f'| {m} {tasks[t]} HYB − R_U32 | {fmt(x["difference"])} | {ci(x["ci95"])} | {ci(x["scene_ci95"])} |')
    lines+=['','| v1+v2固定效应合并（补充） | 合并差值 | 95% CI |','|---|---:|---|']
    for name,x in s['fixed_effect_combined'].items():
        lines.append(f'| {name}（v1对应{x["prior_hypothesis"]}） | {fmt(x.get("estimate"))} | {ci(x.get("ci95"))} |')
    lines+=['','合并按每项逐题配对差值的样本方差/n取逆方差权重，普通正态95%CI；不作为本轮确证结论。两轮帧选择不同，此固定共同效应假设有局限。','',
        '| 题型 | V_unique覆盖率 | V_largest覆盖率 |','|---|---:|---:|']
    for task,c in s['coverage'].items():
        x,y=c['V_unique'],c['V_largest'];lines.append(f'| {tasks[task]} | {x["covered"]}/{x["total"]}（{fmt(x["rate"])}%） | {y["covered"]}/{y["total"]}（{fmt(y["rate"])}%） |')
    u=s['usage'];b=u['ledger']
    lines+=['','## 运行与局限','',
        f'实际尝试{u["attempts"]}次，重试{u["retries"]}次；输入{u["prompt_tokens"]}、输出{u["completion_tokens"]} tokens。已知usage估价¥{b["known_settled_cny"]:.6f}，未知预留¥{b["uncertain_reserve_cny"]:.6f}，总占用¥{b["budget_exposure_cny"]:.6f}/¥12。不是控制台实扣账单。',
        f'链路排除{s["excluded_count"]}条；非stop输出{u["non_stop_outputs"]}条。失败、重试和原始响应保留。返回model：'+', '.join(u['returned_models'])+'；错误类型：'+str(u['errors'])+'。',
        '本轮R_U32均匀抽帧，v1为GPT4Scene选择位置的R_G32，不能把跨轮分数变化只归因于新场景。完整扫描ID不替换；当前候选与vsi_v1的46扫描和房间前缀均不重叠。',
        '同义词表来自570题开发集；Mask3D可能误检、漏检或几何不准，清单没有墙/地板；HYB是程序替模型作答，提示仅两位小数。',
        '历史访问披露：旧vsi_v1/vsi_v2评分函数曾将整份debiased参考列载入内存，虽未对本轮题评分，仍不能声称从未读取；详见SELECTION.md。原开发阶段论文检索也曾返回公开示例。本轮方法先冻结，没有在新题上调整；新题参考只在全部请求封存后读取。',
        '40个候选扫描的1280帧解码及格式核对通过，6帧拼接经助手目视检查；见frame_qa.md。只提交清单/哈希/结果及质控拼图，不提交标注、视频、原始帧或.env。']
    i.text(OUT/'README.md','\n'.join(lines)+'\n')


if __name__=='__main__':analyze()
