"""Reference access only after immutable method/tool freeze and complete run closure."""
from collections import Counter
import math
import statistics

import vsi_metric_confirm_v1_inputs as i
import vsi_metric_confirm_v1_runtime as r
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
    if len(rows)!=483 or {x['id'] for x in rows}!=set(ids):raise ValueError('Wrong reference scope')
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
            scored[model+'_R'][qid]=scored_row(q,base,raw,target,'new_R_G32')
            if q['question_type'] not in TASKS:continue
            for method,version in (('HYB','V_unique'),('LARGEST','V_largest')):
                est=tools[qid]['estimates'][version]
                answer=i.metric.hybrid_answer(est,raw)
                scored[model+'_'+method][qid]=scored_row(q,base,answer,target,'tool_'+version if est['covered'] else 'reused_R_G32')
            if not tools[qid]['estimates']['V_unique']['covered']:
                scored[model+'_H'][qid]=dict(scored[model+'_R'][qid],source='reused_R_G32_uncovered')
            else:
                hint=records[model,'H',qid]
                if hint['status']!='ok':
                    excluded.append(dict(model=model,qid=qid,arm='H',status=hint['status']))
                else:scored[model+'_H'][qid]=scored_row(q,hint,hint.get('answer') or '',target,'new_R_G32_plus_H')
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


def analyze():
    records=closed_records()  # Reference gate must be first.
    questions={q['id']:q for q in i.read(i.LOCAL/'questions.json')['test']}
    tools={x['qid']:x for x in i.read(OUT/'tool_answers.json')}
    refs=references(questions)
    scored,excluded=assemble(questions,tools,records,refs)
    subsets={task:{q for q,row in questions.items() if row['question_type']==task} for task in TASKS}
    hypotheses={}
    specs=[('H1','q36',TASKS[0],'HYB'),('H2','q3',TASKS[0],'HYB'),('H3','q36',TASKS[1],'HYB'),
           ('H4','q3',TASKS[1],'HYB'),('H5','q36',TASKS[0],'H'),('H6','q3',TASKS[0],'H')]
    for h,m,t,a in specs:hypotheses[h]=dict(comparison(scored,m+'_R',m+'_'+a,subsets[t]),model=m,task=t,method=a)
    adjusted=holm([h['p'] if h['p'] is not None else 1. for h in hypotheses.values()])
    for h,p in zip(hypotheses.values(),adjusted,strict=True):
        h.update(p_holm=p,reject_two_sided=p<.05,positive_gain_supported=p<.05 and h['difference'] is not None and h['difference']>0)
    summaries={}
    secondary={}
    coverage={}
    for task,ids in subsets.items():
        coverage[task]={v:dict(covered=sum(tools[q]['estimates'][v]['covered'] for q in ids),total=len(ids),
                              rate=sum(tools[q]['estimates'][v]['covered'] for q in ids)/len(ids)) for v in i.metric.VERSIONS}
        for model in i.MODELS:
            for arm in METHODS:
                rows={q:row for q,row in scored[model+'_'+arm].items() if q in ids}
                summaries[model+'_'+task+'_'+arm]=dict(model=model,task=task,method=arm,**condition_summary(rows))
            secondary[model+'_'+task+'_largest']=comparison(scored,model+'_R',model+'_LARGEST',ids,False)
            secondary[model+'_'+task+'_hybrid_minus_hint']=comparison(scored,model+'_H',model+'_HYB',ids,False)
            for version,arm in (('V_unique','HYB'),('V_largest','LARGEST')):
                covered={q for q in ids if tools[q]['estimates'][version]['covered']}
                secondary[model+'_'+task+'_covered_'+version]=comparison(scored,model+'_R',model+'_'+arm,covered,False)
            if task==TASKS[1]:secondary[model+'_area_hint']=comparison(scored,model+'_R',model+'_H',ids,False)
    baselines={m:condition_summary(scored[m+'_R']) for m in i.MODELS}
    by_task={m:{t:condition_summary({q:row for q,row in scored[m+'_R'].items() if row['question_type']==t}) for t in sorted({q['question_type'] for q in questions.values()})} for m in i.MODELS}
    result=dict(hypotheses=hypotheses,metric_summaries=summaries,coverage=coverage,baseline_all483=baselines,
                baseline_by_subtype=by_task,secondary=secondary,usage=usage_report(),excluded_count=len(excluded),
                freeze_sha256=i.sha(OUT/'freeze.json'),tool_answers_sha256=i.sha(OUT/'tool_answers.json'))
    i.save(OUT/'paired_scores.json',scored);i.save(OUT/'exclusions.json',excluded);i.save(OUT/'scores.json',result)
    report(result)
    return result


def fmt(x):return 'NA' if x is None else f'{100*x:.2f}'
def ci(x):return 'NA' if x is None else '['+', '.join(fmt(v) for v in x)+']'


def report(s):
    names={'R':'R_G32','H':'R_G32+H','HYB':'HYB(V_unique)','LARGEST':'HYB(V_largest)'}
    tasks={TASKS[0]:'距离',TASKS[1]:'面积'}
    lines=['# vsi_metric_confirm_v1：保留题确证','',
        '483道题，46个场景。数值均为0–100分；差值和区间为分数点。主方法与同义词表直接复用开发集冻结版本，尺寸题不干预。','',
        '| 模型 | 题型 | 方法 | 有效题数 | MRA |','|---|---|---|---:|---:|']
    for model in ('q36','q3'):
        for task in TASKS:
            for arm in ('R','H','HYB'):
                row=s['metric_summaries'][model+'_'+task+'_'+arm]
                lines.append(f'| {model} | {tasks[task]} | {names[arm]} | {row["n"]} | {fmt(row["micro_score"])} |')
    lines+=['','| 假设 | 对比 | n | 差值 | 逐题95% CI | Holm p（6项） | 场景聚类95% CI |','|---|---|---:|---:|---|---:|---|']
    for name,h in s['hypotheses'].items():
        lines.append(f'| {name} | {h["model"]} {tasks[h["task"]]} {names[h["method"]]} − R_G32 | {h["n"]} | {fmt(h["difference"])} | {ci(h["ci95"])} | {h["p_holm"]:.6f} | {ci(h["scene_ci95"])} |')
    h=s['hypotheses']['H1']
    lines+=['',f'主假设H1：{"支持正向改善" if h["positive_gain_supported"] else "未支持正向改善"}；六项采用双侧检验和Holm校正，不把未显著解释为等效。','',
        '| 题型 | V_unique覆盖 | V_largest覆盖（次要） |','|---|---:|---:|']
    for t,c in s['coverage'].items():
        a,b=c['V_unique'],c['V_largest'];lines.append(f'| {tasks[t]} | {a["covered"]}/{a["total"]}（{fmt(a["rate"])}%） | {b["covered"]}/{b["total"]}（{fmt(b["rate"])}%） |')
    lines+=['','| 模型（全部题型 R_G32） | 有效题数/483 | 逐题平均 | 官方按任务平均 | 选择题准确率 | 数值MRA | 平均输入token |','|---|---:|---:|---:|---:|---:|---:|']
    for m,b in s['baseline_all483'].items():lines.append(f'| {i.MODELS[m]["model"]} | {b["n"]}/483 | {fmt(b["micro_score"])} | {fmt(b["official_macro"]["overall"])} | {fmt(b["mc_accuracy"])} | {fmt(b["na_mra"])} | {b["mean_prompt_tokens"]:.1f} |')
    lines+=['','## 次要分析','',
        'V_largest、面积提示、覆盖题工具与模型之差，以及HYB−提示的配对差值均见scores.json secondary；以下为描述性区间，不作新增确证判定。','',
        '| 模型 | 题型 | V_largest HYB−R | 95% CI | HYB(V_unique)−提示 | 95% CI |','|---|---|---:|---|---:|---|']
    for m in i.MODELS:
        for t in TASKS:
            a=s['secondary'][m+'_'+t+'_largest'];b=s['secondary'][m+'_'+t+'_hybrid_minus_hint']
            lines.append(f'| {m} | {tasks[t]} | {fmt(a["difference"])} | {ci(a["ci95"])} | {fmt(b["difference"])} | {ci(b["ci95"])} |')
    lines+=['','| 模型 | 题型 | 覆盖题n | 工具MRA | 模型MRA | 差值 | 95% CI |','|---|---|---:|---:|---:|---:|---|']
    for m in i.MODELS:
        for t in TASKS:
            a=s['secondary'][m+'_'+t+'_covered_V_unique'];lines.append(f'| {m} | {tasks[t]} | {a["n"]} | {fmt(a["other_mean"])} | {fmt(a["baseline_mean"])} | {fmt(a["difference"])} | {ci(a["ci95"])} |')
    lines+=['','## 全部题型基线','', '| 题型 | q3逐题分数 | q36逐题分数 |','|---|---:|---:|']
    for t in s['baseline_by_subtype']['q3']:lines.append(f'| {t} | {fmt(s["baseline_by_subtype"]["q3"][t]["micro_score"])} | {fmt(s["baseline_by_subtype"]["q36"][t]["micro_score"])} |')
    u=s['usage'];b=u['ledger']
    lines+=['','## 费用、排除和局限','',
        f'实际新请求尝试{u["attempts"]}次，重试{u["retries"]}次；输入{u["prompt_tokens"]}、输出{u["completion_tokens"]} tokens。已知usage估价¥{b["known_settled_cny"]:.6f}，未知预留¥{b["uncertain_reserve_cny"]:.6f}，预算占用¥{b["budget_exposure_cny"]:.6f}/¥20。不是控制台账单。',
        f'链路排除记录{s["excluded_count"]}条，见exclusions.json；各比较按所涉条件成功集合配对。无效回答计0分，不按正确率删除。非stop输出{u["non_stop_outputs"]}条，保留首token官方解析，未补发。',
        '返回model：'+', '.join(u['returned_models'])+'。错误类型：'+str(u['errors'])+'。',
        '483题与开发集题目不重叠，但45/46场景重叠；额外scene0621_00只含1道面积干预题。同义词表在开发集制定；HYB由程序代答，提示只保留两位小数。Mask3D可能误检、漏检或几何错误；场景聚类区间列作敏感性分析。',
        '开发阶段查论文时曾被搜索工具自动呈现公开示例答案，无法排除与保留题重叠；当时未读取本地保留集答案或模型结果。详情见metric_tool_check_v2/SOURCE_REVIEW_NOTE.md。本次直到全部调用终结才读取这483题参考，未根据得分改方法。',
        'HYB与提示差异仅描述模型使用提示后所得结果，不单独证明其内部是否采用工具值。所有失败、尝试和费用预留保留；视频、图片、标注数据和密钥不提交。']
    i.text(OUT/'README.md','\n'.join(lines)+'\n')


if __name__=='__main__':analyze()
