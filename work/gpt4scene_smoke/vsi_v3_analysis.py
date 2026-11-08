"""Unchanged v2 official scalar scorer/inference; v3 prespecified model contrasts."""
import importlib.util
import sys

import vsi_v3_inputs as i
import vsi_v3_runtime as r
import vsi_v2_analysis as old
import vsi_v1_scoring as s

OUT=i.OUT
spec=importlib.util.spec_from_file_location('_vsi_v3_v1_analysis',i.ROOT/'vsi_v1_analysis.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.i=i;base.r=r;base.OUT=OUT;base.reference_rows=old.reference_rows
PRIMARY=('H1','H2')
TERMS=dict(H1=[('R_G32','M_N_32',1)],H2=[('U_N_32','M_N_32',1)],U_minus_RG=[('R_G32','U_N_32',1)])
for name in i.CONDITIONS[:-1]:TERMS[name+'_minus_T0']=[('T_0',name,1)]
compare,inference,holm,fmt,ci=old.compare,old.inference,old.holm,old.fmt,old.ci


def cross_model(current,previous):
    ids=sorted(set(current['M_N_32'])&set(current['R_G32'])&set(previous['M_N_32'])&set(previous['R_G32']))
    for qid in ids:
        if current['M_N_32'][qid]['scene_id']!=previous['M_N_32'][qid]['scene_id']:raise ValueError('Cross-model question identity mismatch')
    new_effect=[current['M_N_32'][q]['score']-current['R_G32'][q]['score'] for q in ids]
    old_effect=[previous['M_N_32'][q]['score']-previous['R_G32'][q]['score'] for q in ids]
    paired=inference([a-b for a,b in zip(new_effect,old_effect,strict=True)],permutations=False)
    paired.update(paired_ids=ids,new_effect=base.mean(new_effect),previous_effect=base.mean(old_effect),
                  direction='(new M - new RG) - (qwen3-vl-plus M - qwen3-vl-plus RG)',descriptive_only=True)
    table={}
    for condition in i.CONDITIONS:
        common=sorted(set(current[condition])&set(previous[condition]))
        table[condition]=dict(n=len(common),paired_ids=common,
            new_score=base.mean([current[condition][q]['score'] for q in common]),
            previous_score=base.mean([previous[condition][q]['score'] for q in common]))
    return dict(effect_difference=paired,conditions=table,previous_run='vsi_v2; earlier in time')


def analyze():
    scored,excluded=base.load_scored()  # Same terminal guard before reference access.
    comparisons={name:compare(scored,terms,permutations=name in PRIMARY) for name,terms in TERMS.items()}
    adjusted=holm([comparisons[n]['p'] if comparisons[n]['p'] is not None else 1. for n in PRIMARY])
    for name,pv in zip(PRIMARY,adjusted,strict=True):comparisons[name]['p_holm']=pv if comparisons[name]['n'] else None
    rows={qid:row for arm in scored.values() for qid,row in arm.items()}
    tasks={task:compare(scored,TERMS['H1'],restrict=[qid for qid,row in rows.items() if row['task']==task],permutations=False)
           for task in sorted({x['task'] for x in rows.values()})}
    previous={c:{row['qid']:row for row in arm} for c,arm in i.read(i.old.OUT/'paired_scores.json').items() if c in i.CONDITIONS}
    result=dict(model=i.GEN['model'],conditions={c:base.condition_summary(scored[c]) for c in i.CONDITIONS},
        comparisons=comparisons,cross_model=cross_model(scored,previous),by_task_H1=tasks,
        usage=base.usage_report(),scoring_source_commit=s.OFFICIAL_COMMIT,
        primary_metric='question mean; official task macro separately',prior_probes=i.carry())
    i.save(OUT/'scores.json',result)
    i.save(OUT/'paired_scores.json',{c:list(rows.values()) for c,rows in scored.items()})
    i.save(OUT/'exclusions.json',dict(cells=excluded,
        rule='Only terminal transport failures excluded from comparisons involving that condition; invalid answers retain official score.',
        comparisons={k:dict(n=v['n'],included_qids=v['paired_ids']) for k,v in comparisons.items()}))
    write_report(result,len(excluded));return result


def write_report(result,excluded):
    lines=['# vsi_v3 结果','',f'模型：{result["model"]}；570道正式题，10道独立试跑题，输入逐字节复用vsi_v2。',
        '分数为0–100，差值单位为百分点；逐题平均为主指标。','',
        '| 条件 | 成功题数 | 逐题均分 | 官方任务均分 | 选择准确率 | 数值MRA | 平均输入token |','|---|---:|---:|---:|---:|---:|---:|']
    for c,row in result['conditions'].items():
        tokens='NA' if row['mean_prompt_tokens'] is None else f'{row["mean_prompt_tokens"]:.1f}'
        lines.append(f'| {c} | {row["n"]} | {fmt(row["micro_score"])} | {fmt(row["official_macro"]["overall"])} | {fmt(row["mc_accuracy"])} | {fmt(row["na_mra"])} | {tokens} |')
    lines+=['','| 假设 | 配对题数 | 差值 | 95% CI | Holm p | 场景聚类95% CI |','|---|---:|---:|---|---:|---|']
    for n,label in [('H1','H1: M − R_G32'),('H2','H2: M − U')]:
        v=result['comparisons'][n];p='NA' if v['p_holm'] is None else f'{v["p_holm"]:.6f}'
        lines.append(f'| {label} | {v["n"]} | {fmt(v["difference"])} | {ci(v["ci95"])} | {p} | {ci(v["scene_ci95"])} |')
    lines+=['','| 条件 | 同题配对数 | '+result['model']+' | qwen3-vl-plus（较早运行） |','|---|---:|---:|---:|']
    for c,row in result['cross_model']['conditions'].items():lines.append(f'| {c} | {row["n"]} | {fmt(row["new_score"])} | {fmt(row["previous_score"])} |')
    cross=result['cross_model']['effect_difference']
    lines+=['',f'同题编号效应 M−R_G32：新模型{fmt(cross["new_effect"])}，qwen3-vl-plus为{fmt(cross["previous_effect"])}；效应差（新−旧）{fmt(cross["difference"])}，95% CI {ci(cross["ci95"])}，n={cross["n"]}。此项描述性分析不作p值判定。',
        '','| 任务 | H1差值 | 95% CI |','|---|---:|---|']
    for task,v in result['by_task_H1'].items():lines.append(f'| {task} | {fmt(v["difference"])} | {ci(v["ci95"])} |')
    lines+=['','| 描述性比较 | n | 差值 | 95% CI |','|---|---:|---:|---|']
    for name,row in result['comparisons'].items():
        if name not in PRIMARY:lines.append(f'| {name} | {row["n"]} | {fmt(row["difference"])} | {ci(row["ci95"])} |')
    usage=result['usage'];ledger=usage['ledger']
    lines+=['',f'本次实验请求{usage["attempts"]}次（另有此前{ledger["prior_attempts"]}次选型试探），重试{usage["retries"]}次；输入{usage["prompt_tokens"]:,}、输出{usage["completion_tokens"]:,} tokens。',
        f'全vsi_v3已知usage估价¥{ledger["total_known_usage_cny"]:.6f}，未知费用预留¥{ledger["total_unknown_reserve_cny"]:.6f}，预算占用¥{ledger["total_exposure_cny"]:.6f}/¥30；不等于控制台实际扣费。',
        '返回模型：'+', '.join(usage['returned_models'])+'。思考显式关闭；未改变温度、top_p、提示词、图片或评分函数。',
        f'最终链路失败{excluded}格，按涉及条件逐比较剔除；无效格式仍保留官方评分。',
        '模型选择只依据调用兼容性和预定顺序，没有使用正确率。qwen3-vl-plus结果来自更早运行，时间差是局限。',
        '同场景、同题的跨模型比较不能直接推广到新场景；M与R_G32仍存在原始分辨率、压缩及细节差别。']
    text='\n'.join(lines)+'\n'
    # Preserve the initial availability-stop README verbatim in an archive.
    destination=OUT/'README.md'
    archive=OUT/'README_INITIAL_MODEL_CHECK.md'
    if destination.exists():
        if archive.exists() and archive.read_bytes()!=destination.read_bytes():raise ValueError('Unexpected prior README')
        if not archive.exists():
            with archive.open('xb') as f:f.write(destination.read_bytes())
    destination.write_text(text)


if __name__=='__main__':analyze()
