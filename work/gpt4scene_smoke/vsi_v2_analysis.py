"""Preregistered v2 paired inference; references remain closed until all test cells terminate."""
import importlib.util
import sys

import numpy as np
from scipy.stats import t
from statsmodels.stats.weightstats import ttost_paired

import vsi_v2_inputs as i
import vsi_v2_runtime as r
import vsi_v1_scoring as s

OUT=i.OUT
spec=importlib.util.spec_from_file_location('_vsi_v2_v1_analysis',i.ROOT/'vsi_v1_analysis.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.i=i;base.r=r;base.OUT=OUT
PRIMARY=('H1','H2','H3')
TERMS=dict(H1=[('U_N_32','M_N_32',1)],H2=[('R_G32','M_N_32',1)],H3=[('R_G32','U_N_32',1)],D1=[('R_G32','R_U32',1)])
for condition in i.CONDITIONS[:-1]:TERMS['D3_'+condition]=[('T_0',condition,1)]
compare,inference,holm,fmt,ci=base.compare,base.inference,base.holm,base.fmt,base.ci


def reference_rows():
    import pyarrow.parquet as pq
    # Called by the unchanged v1 load_scored only AFTER its terminal ledger guard.
    columns=['id','dataset','scene_name','question_type','ground_truth']
    return pq.read_table(i.p.DEB,columns=columns).to_pylist()+pq.read_table(i.LOCAL/'test_pruned.parquet',columns=columns).to_pylist()


base.reference_rows=reference_rows
load_scored=base.load_scored


def freeze():
    files=[i.ROOT/'vsi_v2_analysis.py',i.ROOT/'test_vsi_v2_analysis.py',i.ROOT/'vsi_v1_analysis.py',
        i.ROOT/'vsi_v1_scoring.py',i.ROOT/'test_vsi_v1_scoring.py',i.p.DEB,i.LOCAL/'test_pruned.parquet',
        i.ROOT/'results/vsi_v1/local_data/official_vsibench_utils.py']
    i.save(OUT/'analysis_manifest.json',dict(sources={str(path):i.sha(path) for path in files},
        bootstrap=1000,permutations=10000,seed=0,primary=list(PRIMARY),
        tost=dict(method='paired t TOST',alpha=0.05,bounds=[-.03,.03],p='max(two one-sided p-values)',
            implementation='statsmodels.stats.weightstats.ttost_paired',ci='90% paired t confidence interval'),
        reference_access='Only after every registered test cell is terminal and every attempt start is settled.'))


def tost(values,margin=.03):
    """Paired TOST of delta against ±3 points; nonsignificance is not equivalence.

    https://www.statsmodels.org/stable/generated/statsmodels.stats.weightstats.ttost_paired.html
    """
    values=np.asarray(values,dtype=float);n=len(values)
    if n<2:return dict(n=n,p=None,equivalent=None,ci90=None,bounds=[-margin,margin])
    if not np.all(np.isfinite(values)):raise ValueError('Nonfinite TOST data')
    point=float(values.mean());se=float(values.std(ddof=1)/np.sqrt(n))
    if se==0:
        low=0. if point>-margin else .5 if point==-margin else 1.
        high=0. if point<margin else .5 if point==margin else 1.
        pv=max(low,high);interval=[point,point]
    else:
        pv,lower,upper=ttost_paired(values,np.zeros(n),-margin,margin)
        low,high=float(lower[1]),float(upper[1]);pv=float(pv)
        half=float(t.ppf(.95,n-1)*se);interval=[point-half,point+half]
    return dict(n=n,difference=point,method='paired t TOST',bounds=[-margin,margin],alpha=.05,
        p=pv,p_lower=low,p_upper=high,ci90=interval,equivalent=pv<.05,
        conclusion='equivalence established within ±3 points' if pv<.05 else 'equivalence not established')


def analyze():
    scored,excluded=load_scored()
    comparisons={name:compare(scored,terms,permutations=name in PRIMARY) for name,terms in TERMS.items()}
    for name,pv in zip(PRIMARY,holm([comparisons[n]['p'] for n in PRIMARY]),strict=True):comparisons[name]['p_holm']=pv
    paired=comparisons['H3']['paired_ids']
    comparisons['H3']['tost']=tost([scored['U_N_32'][qid]['score']-scored['R_G32'][qid]['score'] for qid in paired])
    rows={qid:row for arm in scored.values() for qid,row in arm.items()}
    tasks={task:{name:compare(scored,TERMS[name],restrict=[qid for qid,row in rows.items() if row['task']==task],permutations=False)
        for name in ('H1','H2')} for task in sorted({r['task'] for r in rows.values()})}
    formats={label:{name:compare(scored,TERMS[name],restrict=[qid for qid,row in rows.items() if s.is_mc(row['question_type'])==mc],permutations=False)
        for name in PRIMARY} for label,mc in (('mc',True),('numerical',False))}
    deb=[row['id'] for row in i.read(OUT/'selection.json')['splits']['test'] if row['is_debiased']]
    d4=dict(n_questions=len(deb),status='not_applicable_empty_subset' if not deb else 'descriptive',
        comparisons={name:compare(scored,TERMS[name],restrict=deb,permutations=False) for name in PRIMARY} if deb else {})
    result=dict(conditions={c:base.condition_summary(scored[c]) for c in i.CONDITIONS},comparisons=comparisons,
        by_task=tasks,by_format=formats,D4=d4,usage=base.usage_report(),scoring_source_commit=s.OFFICIAL_COMMIT,
        primary_metric='question-level mean; official task macro reported separately',frame_match=i.read(OUT/'frame_match.json'))
    i.save(OUT/'scores.json',result)
    i.save(OUT/'exclusions.json',dict(cells=excluded,
        rule='Only final request failures excluded from involving contrasts. Invalid answers stay in the denominator and use unchanged official scorer.',
        comparisons={key:dict(n=value['n'],included_qids=value['paired_ids']) for key,value in comparisons.items()}))
    i.save(OUT/'paired_scores.json',{c:list(arm.values()) for c,arm in scored.items()})
    write_readme(result,len(excluded))
    return result


def write_readme(result,excluded):
    lines=['# vsi_v2 结果','',
        'qwen3-vl-plus；新题580道，10道试跑、570道正式。实际45个场景来自vsi_v1同一46场景池，与vsi_v1全部493道题互斥。',
        '分数以0–100表示，差值为百分点。逐题平均为主指标；官方按任务宏平均另列。','',
        '| 条件 | 成功题数 | 逐题均分 | 官方任务均分 | 选择准确率 | 数值MRA | 平均输入token |','|---|---:|---:|---:|---:|---:|---:|']
    for name,row in result['conditions'].items():
        token='NA' if row['mean_prompt_tokens'] is None else f'{row["mean_prompt_tokens"]:.1f}'
        lines.append(f'| {name} | {row["n"]} | {fmt(row["micro_score"])} | {fmt(row["official_macro"]["overall"])} | {fmt(row["mc_accuracy"])} | {fmt(row["na_mra"])} | {token} |')
    labels=dict(H1='H1: M − U',H2='H2: M − R_G32',H3='H3: U − R_G32')
    lines+=['','| 确证假设 | 配对题数 | 差值 | 95% CI | Holm p | 场景聚类95% CI |','|---|---:|---:|---|---:|---|']
    for name in PRIMARY:
        row=result['comparisons'][name]
        lines.append(f'| {labels[name]} | {row["n"]} | {fmt(row["difference"])} | {ci(row["ci95"])} | {row["p_holm"]:.6f} | {ci(row["scene_ci95"])} |')
    eq=result['comparisons']['H3']['tost']
    lines+=['',f'H3 TOST：界限±3分，p={eq["p"]:.6f}，90%配对t区间 {ci(eq["ci90"])}；'+('成立：可判等效。' if eq['equivalent'] else '未建立等效，不能据差异不显著宣称相同。'),
        '','| 任务 | H1: M − U [95% CI] | H2: M − R_G32 [95% CI] |','|---|---|---|']
    for task,rows in result['by_task'].items():
        a,b=rows['H1'],rows['H2'];lines.append(f'| {task} | {fmt(a["difference"])} {ci(a["ci95"])} | {fmt(b["difference"])} {ci(b["ci95"])} |')
    lines+=['','| 描述性比较 | 配对题数 | 差值 | 95% CI |','|---|---:|---:|---|']
    for name,label in [('D1','D1: R_U32 − R_G32')]+[('D3_'+c,c+' − T_0') for c in i.CONDITIONS[:-1]]:
        row=result['comparisons'][name];lines.append(f'| {label} | {row["n"]} | {fmt(row["difference"])} | {ci(row["ci95"])} |')
    frames=result['frame_match'];first,last=frames['verified_scene_first_percent'],frames['verified_scene_last_percent']
    lines+=['',f'帧匹配：{frames["gate"]["frames"]}帧中{frames["gate"]["unmatched"]}帧对不上，46/46场景通过。GPT4Scene首帧视频位置中位数/最小值为{first["median"]:.2f}%/{first["minimum"]:.2f}%；尾帧为{last["median"]:.2f}%/{last["minimum"]:.2f}%。因此这些输入确实覆盖视频开头，均匀抽帧额外覆盖到100%结尾。',
        '', '## 运行与局限','',
        '这是同场景、新题的题目层面重复，不是场景层面重复。新题均为官方full配置中的pruned题，D4 debiased子集为空，报告不适用。',
        'R_G32与M_N_32视角对应，但原视频640×480、GPT4Scene原帧1296×968；统一长边512后仍存在分辨率、压缩及细节差异。H2不能完全分离这些差异。',
        'U_N_32逐字节复用vsi_v1去编号图：自动残留5/1472帧（0.34%），旧助手非盲检查另发现边缘残留；没有重新修图。',
        f'最终链路失败{excluded}格，仅从涉及该条件的比较中剔除；格式无效按官方评分保留。各比较排除清单见exclusions.json。',
        '描述性任务/题型结果未做多重检验；三项确证差异检验做Holm校正，TOST为预先固定的补充等效检验（alpha=0.05）。',
        '实现直接复用vsi_v1提示词、生成参数、官方解析/MRA、bootstrap及符号置换函数；未按结果调整协议。']
    u=result['usage'];ledger=u['ledger']
    lines+=['',f'实际请求{u["attempts"]}次，重试{u["retries"]}次，超时{u["timeouts"]}次；输入{u["prompt_tokens"]:,} tokens，输出{u["completion_tokens"]:,} tokens。',
        f'按usage估价已知¥{ledger["known_settled_cny"]:.4f}，未知用量预留¥{ledger["completed_uncertain_reserve_cny"]:.4f}，预算占用¥{ledger["budget_exposure_cny"]:.4f} / ¥25；不代表控制台实际扣费。',
        '返回模型：'+', '.join(u['returned_models'])+'。',
        '试跑、下载、帧对应和失败/重试记录均保留；数据集和视频/抽帧未提交。']
    with (OUT/'README.md').open('x') as stream:stream.write('\n'.join(lines)+'\n')


if __name__=='__main__':
    if sys.argv[1]=='freeze':freeze()
    elif sys.argv[1]=='score':analyze()
    else:raise SystemExit('freeze / score required')
