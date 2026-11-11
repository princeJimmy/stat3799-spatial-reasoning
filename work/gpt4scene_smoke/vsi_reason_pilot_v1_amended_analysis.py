"""Score matched development cohorts only after the 730-cell amended closure."""
from collections import defaultdict
from statistics import mean
import math
from pathlib import Path

import vsi_reason_pilot_v1_inputs as i
import vsi_reason_pilot_v1_runtime as r
import vsi_reason_pilot_v1_usage as usage
import vsi_reason_pilot_v1_analysis as original
import vsi_reason_pilot_v1_amended as a
import vsi_v1_scoring as scorer

P,ROOT,A=a.P,a.ROOT,a.A
SCOPES={'thinking100':('R_G32','RL','TH','THL'),'uniform265':('R_G32','U32','U64')}
LABELS=dict(original.LABELS)
CMP_LABEL={'TH - R_G32':'TH − R_G32','THL - TH':'(TH+L) − TH','THL - R_G32':'(TH+L) − R_G32','U32 - R_G32':'U32 − R_G32','U64 - U32':'U64 − U32','list_x_thinking':'清单 × 推理'}


def cost_effect(cost_delta,point_delta):
    if cost_delta is None:return dict(cost_difference_cny=None,gain_points=point_delta,signed_ratio=None,cny_per_point_gained=None,interpretation='成本未知')
    ratio=cost_delta/point_delta if abs(point_delta)>1e-12 else None
    return dict(cost_difference_cny=cost_delta,gain_points=point_delta,signed_ratio=ratio,
                cny_per_point_gained=ratio if point_delta>1e-12 else None,
                interpretation='无提升' if point_delta<=1e-12 else '省钱且提分' if cost_delta<0 else '每提高1分')


def average(values):
    known=[x for x in values if x is not None]
    return {'n':len(values),'known_n':len(known),'mean':mean(known) if known else None}


def resources(group,c):
    records=[row['conditions'][c] for row in group]
    avgcost=average([x['known_cost_microcny']/1e6 if x['known_cost_microcny'] is not None else None for x in records])
    return dict(n=len(records),input_tokens=average([(x['usage'] or {}).get('prompt_tokens') for x in records]),
        output_tokens=average([x['token_breakdown']['output_tokens'] for x in records]),reasoning_tokens=average([x['token_breakdown']['reasoning_tokens'] for x in records]),
        answer_tokens=average([x['token_breakdown']['answer_tokens'] for x in records]),known_cost_per_question_cny=avgcost['mean'] if avgcost['known_n']==len(records) else None,
        known_cost_microcny=sum(x['known_cost_microcny'] or 0 for x in records),unknown_reserve_microcny=sum(x['unknown_reserve_microcny'] or 0 for x in records) if c not in ('R_G32','RL') else None,
        unparseable=sum(not x['parse_valid'] for x in records),truncated=sum(x['finish_reason']=='length' for x in records),
        unknown_finish_reason=sum(x['finish_reason'] is None for x in records),transport_failures=sum(x['status']!='ok' for x in records),
        historical=c in ('R_G32','RL'))


def costdiff(summ,a,b):
    x=summ[a]['known_cost_per_question_cny'];y=summ[b]['known_cost_per_question_cny']
    return x-y if x is not None and y is not None else None


def summarize(rows,ids):
    out={}
    for scope,cs in SCOPES.items():
        subset=[row for row in rows if scope=='uniform265' or row['qid'] in ids]
        data={'question_ids':[row['qid'] for row in subset],'conditions':list(cs),'by_task':{}}
        for t in (*i.TASKS,'all'):
            g=[row for row in subset if t=='all' or row['question_type']==t]
            if not g:continue
            avg={c:mean(row['conditions'][c]['score'] for row in g) for c in cs};res={c:resources(g,c) for c in cs};diffs={}
            for name,weights in original.CONTRASTS.items():
                use='thinking100' if set(weights) & a.THINK else 'uniform265'
                if scope!=use:continue
                diff=original.paired(g,weights)
                diff['passes']=diff['difference']>=.03 and diff['ci95'][0]>0 if t=='all' else None
                if len(weights)==2:
                    other=next(k for k,v in weights.items() if v==-1);cond=next(k for k,v in weights.items() if v==1)
                    diff['cost_effectiveness']=cost_effect(costdiff(res,cond,other),100*diff['difference'])
                diffs[name]=diff
            for c in cs:
                res[c]['cost_vs_R_G32']=cost_effect(costdiff(res,c,'R_G32'),100*(avg[c]-avg['R_G32'])) if c!='R_G32' else None
            data['by_task'][t]=dict(n=len(g),scenes=len({x['scene_id'] for x in g}),means=avg,comparisons=diffs,resources=res)
        out[scope]=data
    return out


def read_rows(plan,cells):
    selected=i.read(P/'selection.json');ids=set(selected['all_ids']);th=set(i.read(P/'thinking_subset.json')['thinking_ids'])
    m=i.read(P/'analysis_manifest.json')['sources'];ref=ROOT/'results/vsi_v2/local_data/test_pruned.parquet'
    a.require(i.sha(ref)==m[str(ref)],'Development reference file hash changed')
    import pyarrow.parquet as pq
    with ref.open('rb') as stream:
        projected=pq.read_table(stream,columns=['id','scene_name','question_type','ground_truth'],filters=[('id','in',sorted(ids))]).to_pylist()
    refs={x['id']:x for x in projected};a.require(len(projected)==len(refs)==265 and set(refs)==ids,'Wrong reference projection')
    cellmap={(c['qid'],c['config']):c for c in cells}
    costs=defaultdict(lambda:[0,0,0]); attempts=0
    for path in sorted((r.PRIVATE/'attempts').glob('*.json')):
        x=i.read(path);v=costs[x['cell_id']];v[0]+=x['settled_known_microcny'];v[1]+=x['uncertain_reserve_microcny'];v[2]+=1;attempts+=1
    rows=[]
    for row in selected['rows']:
        qid=row['id'];scene=row['scene_name'];typ=row['question_type'];target=refs[qid];items={}
        a.require((target['scene_name'],target['question_type'])==(scene,typ),'Reference identity mismatch')
        cs=['R_G32','U32','U64']+(['RL','TH','THL'] if qid in th else [])
        for c in cs:
            if c in ('RL','R_G32'):
                path=(ROOT/'results/vsi_v3/local_data/experiment/runtime/responses'/f'test_R_G32_{scene}_{qid}.json' if c=='R_G32' else ROOT/'results/vsi_objlist_v1/local_data/runtime/responses'/f'stage1_q36_RL_{scene}_{qid}.json')
                a.require(i.sha(path)==m[str(path)],'Historical control hash mismatch');v=i.read(path);cost=r.known_cost(v.get('usage'));unknown=None;n=None
            else:
                cell=cellmap[qid,c];v=i.read(r.PRIVATE/'responses'/f'{cell["cell_id"]}.json');a.require(cell['cell_sha256']==v['cell_sha256'],'Wrong new response')
                cost,unknown,n=costs[cell['cell_id']]
            a.require((v['qid'],v['scene_id'],v['question_type'])==(qid,scene,typ),'Control/response mismatch')
            state=v['status'];answer=(v.get('answer') or '') if state=='ok' else ''
            score=scorer.score(answer,typ,target['ground_truth']);a.require(math.isfinite(score) and 0<=score<=1,'Invalid official score')
            items[c]=dict(answer=answer,score=score,parse_valid=scorer.parsed_answer(answer,typ) is not None,status=state,finish_reason=v.get('finish_reason'),usage=v.get('usage'),
                token_breakdown=usage.split(v.get('usage'),c in a.THINK,v.get('reasoning_content') or ''),known_cost_microcny=cost,unknown_reserve_microcny=unknown,attempts=n)
        rows.append(dict(qid=qid,scene_id=scene,question_type=typ,thinking_subset=qid in th,conditions=items))
    b=i.read(r.PRIVATE/'budget_ledger.json')
    a.require(attempts==b['attempts_started'] and sum(v[0] for v in costs.values())==round(1e6*b['known_settled_cny']) and sum(v[1] for v in costs.values())==round(1e6*b['completed_uncertain_reserve_cny']) and b['inflight_attempts']==0,'Final ledger reconciliation failed')
    return rows,b


def ci(xs):return '[{:+.2f}, {:+.2f}]'.format(*(100*x for x in xs))
def num(x,n=2):return f'{x:.{n}f}' if x is not None else '—'
def ratio(x):return '基准' if x is None else ('无提升' if x['interpretation']=='无提升' else num(x['cny_per_point_gained'],5))


def report(scores):
    tables=scores['cohorts'];b=scores['budget'];lines=['# vsi_reason_pilot_v1：思考、物体清单和均匀抽帧（开发集）','',
        '模型 `qwen3.6-plus-2026-04-02`。思考与交互使用同一分层100题（距离35、尺寸30、面积14、计数21）；抽帧使用全部265题（83、108、14、60）。MRA为逐题平均，0–100分；原试跑80格包含在内，只计算一次。','','| 配对范围 | 条件 | 距离 | 尺寸 | 面积 | 计数 | 合计 MRA |','|---|---|---:|---:|---:|---:|---:|']
    for scope,g in tables.items():
        d=g['by_task'];n=d['all']['n']
        for c in g['conditions']:lines.append('| '+str(n)+' | '+LABELS[c]+' | '+' | '.join(num(100*d[t]['means'][c]) for t in (*i.TASKS,'all'))+' |')
    lines+=['','| 配对比较 | 题数 | 差值（分） | 按题95% CI | 按场景95% CI | 开发门槛 | 元/题/提高1分 |','|---|---:|---:|---|---|---|---:|']
    for name in original.CONTRASTS:
        scope='thinking100' if set(original.CONTRASTS[name])&a.THINK else 'uniform265';x=tables[scope]['by_task']['all']['comparisons'][name]
        lines.append(f'| {CMP_LABEL[name]} | {x["n"]} | {100*x["difference"]:+.2f} | {ci(x["ci95"])} | {ci(x["scene_ci95"])} | {"通过" if x["passes"] else "不通过"} | {ratio(x["cost_effectiveness"]) if "cost_effectiveness" in x else "不适用"} |')
    lines+=['','交互为 [(TH+L)−TH]−[(R+L)−R_G32]。合计差值≥3分且按题区间下限>0才通过。分型仅描述，未作多重校正；仅为开发结果。','','| 题数 | 条件 | 平均输入token | 平均输出token | 平均思考token | 平均回答token | 单题已知成本（元） | 较同题R_G32每提1分成本（元） | 无法解析 | 截断 | 链路终结失败 |','|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for g in tables.values():
        for c,x in g['by_task']['all']['resources'].items():
            fields=[str(x['n']),LABELS[c]]+[num(x[k]['mean']) for k in ('input_tokens','output_tokens','reasoning_tokens','answer_tokens')]+[num(x['known_cost_per_question_cny'],6),ratio(x['cost_vs_R_G32']),str(x['unparseable']),str(x['truncated']),str(x['transport_failures'])]
            lines.append('| '+' | '.join(fields)+' |')
    lines+=['',f'本轮累计 {b["attempts_started"]} 次尝试（含试跑和重试），已知用量估价 ¥{b["known_settled_cny"]:.6f}，失败未知预留 ¥{b["completed_uncertain_reserve_cny"]:.6f}，总预算占用 ¥{b["budget_exposure_cny"]:.6f}/¥40。未把未知预留当作实际扣费。',
            '单题成本使用所有已知尝试费用；历史两项对照按已保存 usage 估价，不计入本次预算。成本差除以同批平均得分差（百分点）；得分不升时报告“无提升”，原始有符号商和成本差见 scores.json。原始思考文本与答案分别保存，仅用最终答案评分。无法解析及链路终结失败计0，不剔除。','','## 按题型的配对比较','', '| 题型 | 比较 | 题数 | 差值（分） | 按题95% CI | 按场景95% CI |','|---|---|---:|---:|---|---|']
    for task in i.TASKS:
        for name,weights in original.CONTRASTS.items():
            scope='thinking100' if set(weights)&a.THINK else 'uniform265';x=tables[scope]['by_task'][task]['comparisons'][name]
            lines.append(f'| {original.TASK_LABELS[task]} | {CMP_LABEL[name]} | {x["n"]} | {100*x["difference"]:+.2f} | {ci(x["ci95"])} | {ci(x["scene_ci95"])} |')
    lines+=['','限制：100题按预定比例抽取，其题型构成和265题不同；两行历史R_G32代表不同题集。历史对照来自更早的调用；思考条件同时将最终回答上限改为4096。费用以冻结标准价及返回用量估算，不等于云账单。','']
    return '\n'.join(lines)


def analyze():
    plan,cells,_=a.verified(False);closure=i.read(P/'RUN_CLOSED.json')
    a.require(closure['reason']=='all_730_amended_cells_terminal' and closure['freeze_sha256']==i.sha(A/'freeze.json'),'Wrong scoring closure')
    a.verify_scope(cells);a.require(not a.pending(cells),'Scoring before completion forbidden')
    expected={str(p.relative_to(ROOT)) for d in ('attempt_starts','attempts','responses') for p in (r.PRIVATE/d).glob('*.json')}
    a.require(set(closure['records'])==expected and all(i.sha(ROOT/k)==v for k,v in closure['records'].items()),'Closed runtime records changed')
    rows,b=read_rows(plan,cells);ids=set(i.read(P/'thinking_subset.json')['thinking_ids']);tables=summarize(rows,ids)
    for label,counts in [('thinking100',a.COUNTS),('uniform265',i.COUNTS)]:
        out=tables[label]['by_task'];a.require(all(out[t]['n']==n for t,n in counts.items()) and out['all']['n']==sum(counts.values()),'Analysis cohort denominator mismatch')
    scores=dict(development_only=True,cohorts=tables,budget=b,bootstrap_reps=1000,seed=0,mra_raw_scale='0-1, report multiplied by 100',official_scoring_commit=scorer.OFFICIAL_COMMIT,
                amended_freeze_sha256=i.sha(A/'freeze.json'),closed_run_sha256=i.sha(P/'RUN_CLOSED.json'))
    i.save(P/'paired_scores.json',rows);i.save(P/'scores.json',scores);body=report(scores)
    a.require((P/'README.md').read_bytes()==(A/'pilot_snapshot/README.md').read_bytes() or (P/'README.md').read_text()==body,'Unexpected README edit')
    a.update_doc(P/'README.md',body);i.save(P/'RESULTS.sha256.json',{k:i.sha(P/k) for k in ('README.md','scores.json','paired_scores.json','RUN_CLOSED.json','thinking_subset.json')})
    return scores
