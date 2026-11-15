"""Seal q3 answers, then perform the original paired analysis and same-item model contrast."""
from collections import Counter
from statistics import mean

import routed_confirm_q3_v1_inputs as i
from routed_confirm_q3_v1_runtime import PRIVATE
import vsi_v1_scoring as scoring
from vsi_v1_analysis import inference

prior = i.private_module('routed_confirm_v1_analysis')
prior.i, prior.rt, prior.PRIVATE = i, i.router, PRIVATE
router, points, ci = i.router, prior.points, prior.ci
HYPOTHESES, NAMES = prior.HYPOTHESES, prior.NAMES


def new_records():
    closure=i.read(i.OUT/'RUN_CLOSED.json')
    i.verify(closure['record_hashes'])
    plans={p:i.load_plan(p,False) for p in ('pilot','test')}
    expected={c['cell_id'] for plan in plans.values() for c in plan['cells']}
    if expected!={p.stem for p in (PRIVATE/'responses').glob('*.json')}:
        raise ValueError('Incomplete or unexpected terminal cells')
    result={}
    for c in plans['test']['cells']:
        path=PRIVATE/'responses'/f'{c["cell_id"]}.json'
        r=i.read(path)
        if r['cell_sha256']!=c['cell_sha256'] or i.sha(path)!=closure['record_hashes'][str(path)]:
            raise ValueError('Historical response hash mismatch')
        result[c['group'],c['qid'],c['arm']]=r
    return result


def seal():
    records=new_records()
    subjects=i.read(i.OUT/'selection.json')['subjects']
    old=i.read(i.OUT/'baseline_index.json')
    pools=i.read(i.OUT/'candidates.json')
    coeff=i.read(i.DEV/'final_coefficients.json')[i.COEFFICIENT_KEY]
    predictions, excluded=[],[]
    for q in subjects:
        g,qid,task=q['group'],q['id'],q['task']
        pool=pools[str(qid)]
        if str(qid) in old:
            src=old[str(qid)]
            i.verify({src['path']:src['sha256']})
            base=i.read(src['path'])
        else:
            base=records[g,qid,'R']
        listed=records[g,qid,'RL'] if task==router.SIZE else None
        for arm,r in (('R',base),('RL',listed)):
            if r is None:
                continue
            prior.check_record(r,q,arm)
            if r['model_key']!='q3' or r['config']!='q3_'+arm:
                raise ValueError('Incorrect baseline model or arm')
            if r['status']!='ok':
                excluded.append(dict(group=g,qid=qid,arm=arm,status=r['status'],cell_id=r['cell_id']))
        row=dict(group=g,qid=qid,scene=q['scene_id'],task=task,mode=pool['mode'],
                 candidate_count=len(pool['candidates']),baseline_cell=base['cell_id'],
                 list_cell=listed['cell_id'] if listed else None,answers={})
        if base['status']=='ok':
            raw=base.get('answer') or ''
            row['answers']=dict(R=raw,HYB=router.metric.hybrid_answer(pool['unique'],raw),
                                A=router.corrected(raw,task,coeff[task]['coefficient']))
            if listed is None or listed['status']=='ok':
                row['route_trace']=router.route(task,raw,pool,(listed.get('answer') or '') if listed else None)
                row['answers']['route']=row['route_trace']['answer']
        predictions.append(row)
    i.save(i.OUT/'predictions.json',predictions)
    i.text(i.OUT/'predictions.sha256',i.sha(i.OUT/'predictions.json')+'  predictions.json\n')
    i.save(i.OUT/'exclusions.json',excluded)
    return predictions


def cross_model(current,previous):
    def index(rows):
        result={(r['group'],r['qid']):r for r in rows}
        if len(result)!=len(rows):
            raise ValueError('Duplicate paired ID')
        return result
    q3,q36=index(current),index(previous)
    if q3.keys()!=q36.keys():
        raise ValueError('Mismatched holdout identities')
    for key,r in q3.items():
        if (r['scene'],r['task'])!=(q36[key]['scene'],q36[key]['task']):
            raise ValueError('Cross-model item has different scene or task')
    result={}
    for g in (1,2):
        result[g]={}
        for h,task in HYPOTHESES.items():
            eligible=sorted(k for k,r in q3.items() if k[0]==g and (task is None or r['task']==task))
            pairs=[k for k in eligible if all({'R','route'}<=model[k]['scores'].keys() for model in (q3,q36))]
            table={}
            vectors=[]
            for name,model in (('q3',q3),('q36',q36)):
                raw=[model[k]['scores']['R'] for k in pairs]
                routed=[model[k]['scores']['route'] for k in pairs]
                gains=[b-a for a,b in zip(raw,routed,strict=True)]
                table[name]=dict(baseline=mean(raw) if raw else None,routed=mean(routed) if raw else None,
                                 gain=mean(gains) if gains else None)
                vectors.append(gains)
            deltas=[a-b for a,b in zip(*vectors,strict=True)]
            stats=inference(deltas,permutations=False)
            result[g][h]=dict(n=len(pairs),eligible=len(eligible),paired_ids=[k[1] for k in pairs],models=table,
                              q3_minus_q36=stats['difference'],ci95=stats['ci95'])
    return result


def markdown(sc):
    primary,secondary,meta,cross,cost=(sc[k] for k in ('primary','secondary','meta','cross_model','cost'))
    lines=['# qwen3-vl-plus 路由器重复实验','',
           'MRA 取逐题平均值，满分 100。留出集 1 使用 GPT4Scene 所选时刻的 32 帧原视频，留出集 2 使用均匀抽取的 32 帧。',
           '','| 题型 | 第一批配对题数 | 看图 | 路由 | 第二批配对题数 | 看图 | 路由 |','|---|---:|---:|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        line=[NAMES[task]]
        for g in (1,2):
            a=primary[g][h]
            line.extend([str(a['n']),points(a['baseline']),points(a['method'])])
        lines.append('| '+' | '.join(line)+' |')
    lines+=['','## 确证检验','',
            '| 假设 | 第一批差值 [题级 95% CI] | Holm p | 场景 95% CI | 第二批差值 [题级 95% CI] | Holm p | 场景 95% CI | 固定效应合并 [95% CI] |',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        line=[h+' '+NAMES[task]]
        for g in (1,2):
            a=primary[g][h]
            line.extend([points(a['difference'],True)+' '+ci(a['ci95']),f'{a["p_holm"]:.4f}',ci(a['scene_ci95'])])
        m=meta[h]
        line.append(points(m['estimate'],True)+' '+ci(m['ci95']) if m['estimable'] else '不可估')
        lines.append('| '+' | '.join(line)+' |')
    for g in (1,2):
        passed=[h for h,a in primary[g].items() if a['p_holm']<.05 and a['difference']>0]
        lines+=['',f'第 {g} 批正向且通过 Holm 校正的假设有 {len(passed)} 项'+('（'+'、'.join(passed)+'）。' if passed else '。')]
    lines+=['','## 同题跨模型对照','',
            'q3 为本次 qwen3-vl-plus，q36 为先前的 qwen3.6-plus-2026-04-02。增益差为 q3 增益减 q36 增益，CI 由同题的四个分数配对计算。','',
            '| 留出集 | 题型 | 共同题数 | q3 看图 | q3 路由 | q3 增益 | q36 看图 | q36 路由 | q36 增益 | 增益差 [95% CI] |',
            '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for g in (1,2):
        for h,task in HYPOTHESES.items():
            a=cross[g][h]
            line=[str(g),NAMES[task],str(a['n'])]
            for model in ('q3','q36'):
                v=a['models'][model]
                line.extend([points(v['baseline']),points(v['routed']),points(v['gain'],True)])
            line.append(points(a['q3_minus_q36'],True)+' '+ci(a['ci95']))
            lines.append('| '+' | '.join(line)+' |')
    lines+=['','## 次要分析','',
            '| 留出集 | 距离分组 | 配对题数 | 看图 MRA | C1 MRA | 神谕 MRA |','|---|---|---:|---:|---:|---:|']
    for g in (1,2):
        for mode,name in (('unique','唯一匹配'),('multiple','多分量'),('unmatched_or_rejected','无候选或被拒')):
            a=secondary[g]['distance_modes'][mode]
            lines.append(f'| {g} | {name} | {a["C1"]["n"]} | {points(a["C1"]["baseline"])} | {points(a["C1"]["method"])} | {points(a["oracle"]["method"])} |')
        a=secondary[g]['distance_oracle']
        lines.append(f'| {g} | 距离合计 | {a["n"]} | {points(a["baseline"])} | {points(primary[g]["H2"]["method"])} | {points(a["method"])} |')
    lines+=['','| 范围 | 第一批路由减 HYB [题级 CI] | 第一批路由减 A [题级 CI] | 第二批路由减 HYB [题级 CI] | 第二批路由减 A [题级 CI] |','|---|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        line=[NAMES[task]]
        for g in (1,2):
            for method in ('HYB','A'):
                a=secondary[g]['comparators'][h][method]
                line.append(points(a['difference'],True)+' '+ci(a['ci95']))
        lines.append('| '+' | '.join(line)+' |')
    lines+=['','HYB 使用唯一匹配的工具值。A 使用 q3 在开发集拟合的分题型比例校正。神谕只在评分阶段访问真值，用于度量距离候选集合的上限。次要分析的场景 CI 和配对 ID 见 scores.json。',
            '','## 用量与历史访问','',
            f'复用 {sc["reused_baselines"]} 条历史 q3 基线。开发试跑 5 格，正式 221 格，合计 {cost["attempts"]} 次请求，其中 {cost["retries"]} 次重试。'
            f'返回模型 {", ".join(cost["returned_models"])}。输入 {cost["input_tokens"]:,}、输出 {cost["output_tokens"]:,} token。'
            f'按返回用量和注册单价计算为 ¥{cost["known_cny"]:.5f}，未知预留 ¥{cost["unknown_cny"]:.5f}，预算上限 ¥8。'
            f'正式链路排除 {sc["n_excluded_records"]} 条，成功返回中无法解析 {sc["unparseable_arms"]} 条。',
            '', '在本轮读取参考答案前，全部 386 道题的预测均已封存。q36 此前在相同留出题和同一路由器上评分。面积校正系数在 GPT4Scene 选帧下拟合，第二批采用均匀抽帧。历史访问和运行时间差异见 DISCLOSURE.md。']
    return '\n'.join(lines)+'\n'


def analyze():
    predictions=seal()
    refs=prior.references(predictions)
    pools=i.read(i.OUT/'candidates.json')
    scored=[]
    for row in predictions:
        task,qid=row['task'],row['qid']
        answers=dict(row['answers'])
        target=refs[qid]['ground_truth']
        if task==router.DIST and 'R' in answers:
            answers['oracle']=router.fusion.oracle_prediction(answers['R'],pools[str(qid)],float(target))['answer']
        scores={name:scoring.score(answer,task,target) for name,answer in answers.items()}
        if any(not 0<=s<=1 for s in scores.values()):
            raise ValueError('Official MRA outside [0,1]')
        scored.append(dict(group=row['group'],qid=qid,scene=row['scene'],task=task,mode=row['mode'],
                           scores=scores,oracle_answer=answers.get('oracle')))
    result=prior.summarize(scored)
    secondary_file=i.OLD/'per_question.json'
    i.verify_blob(secondary_file,i.read(i.OUT/'freeze.json')['q36_per_question_git_blob'])
    result.update(cross_model=cross_model(scored,i.read(secondary_file)),cost=prior.usage(),
                  reused_baselines=len(i.read(i.OUT/'baseline_index.json')),
                  n_excluded_records=len(i.read(i.OUT/'exclusions.json')),
                  unparseable_arms=sum(scoring.parsed_answer(r['answers'][arm],r['task']) is None for r in predictions
                      for arm in (('R','route') if r['task']==router.SIZE else ('R',)) if arm in r['answers']))
    i.save(i.OUT/'per_question.json',scored)
    i.save(i.OUT/'scores.json',result)
    i.text(i.OUT/'README.md',markdown(result))


if __name__=='__main__':
    analyze()
