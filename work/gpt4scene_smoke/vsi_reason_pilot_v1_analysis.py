"""Score only after closure; exact official MRA and fixed paired comparisons."""
from collections import Counter
import json
from pathlib import Path
import statistics

import metric_tool_check_v1 as stats
import vsi_v1_scoring as scoring
import vsi_reason_pilot_v1_inputs as i
import vsi_reason_pilot_v1_runtime as runtime

OUT,ROOT=i.OUT,i.ROOT
ALL_CONDITIONS=('R_G32','RL','TH','THL','U32','U64')
LABELS={'R_G32':'R_G32','RL':'R+L','TH':'TH','THL':'TH+L','U32':'U32','U64':'U64'}
TASK_LABELS=dict(zip(i.TASKS,('距离','尺寸','面积','计数')))
CONTRASTS={
    'TH - R_G32':{'TH':1,'R_G32':-1},
    'THL - TH':{'THL':1,'TH':-1},
    'THL - R_G32':{'THL':1,'R_G32':-1},
    'U32 - R_G32':{'U32':1,'R_G32':-1},
    'U64 - U32':{'U64':1,'U32':-1},
    'list_x_thinking':{'THL':1,'TH':-1,'RL':-1,'R_G32':1}}


def paired(rows,weights):
    values=[sum(r['conditions'][c]['score']*weight for c,weight in weights.items()) for r in rows]
    return stats.paired_ci(values,[r['scene_id'] for r in rows],1000)


def describe(rows):
    result={}
    for label in (*i.TASKS,'all'):
        group=[r for r in rows if label=='all' or r['question_type']==label]
        result[label]=dict(n=len(group),conditions={c:statistics.mean(r['conditions'][c]['score'] for r in group) for c in ALL_CONDITIONS},
             comparisons={name:paired(group,weights) for name,weights in CONTRASTS.items()})
        for c in result[label]['comparisons'].values():
            c['passes']=c['difference']>=.03 and c['ci95'][0]>0 if label=='all' else None
    return result


def token_summary(rows,attempts):
    result={}
    for condition in ALL_CONDITIONS:
        cells=[r['conditions'][condition] for r in rows]
        calls=[a for a in attempts if a['config']==condition]
        historical=condition in ('R_G32','RL')
        def avg(values):
            good=[v for v in values if v is not None]
            return dict(mean=statistics.mean(good) if good else None,known_n=len(good),total_n=len(values))
        cost_values=[runtime.known_cost(r.get('usage')) for r in (cells if historical else calls)]
        known=sum(v for v in cost_values if v is not None)/1e6
        result[condition]=dict(n=len(cells),historical_cost_not_new=historical,
          input_tokens=avg([(r.get('usage') or {}).get('prompt_tokens') for r in cells]),
          completion_tokens=avg([(r.get('usage') or {}).get('completion_tokens') for r in cells]),
          reasoning_tokens=avg([(r.get('token_breakdown') or {}).get('reasoning_tokens') for r in cells]),
          answer_tokens=avg([(r.get('token_breakdown') or {}).get('answer_tokens') for r in cells]),
          attempts=len(calls) if not historical else None, known_cost_cny=known,mean_cost_cny=known/len(cells),
          uncertain_reserve_cny=sum(a.get('uncertain_reserve_microcny',0) for a in calls)/1e6,
          unparseable=sum(not r['parse_valid'] for r in cells),truncated=sum(r.get('finish_reason')=='length' for r in cells),
          finish_reason_unknown=sum(r.get('finish_reason') is None for r in cells),
          transport_failure=sum(r.get('status')!='ok' for r in cells))
    return result


def report(scores):
    d=scores['by_task']; tokens=scores['tokens'];b=scores['budget']
    lines=['# vsi_reason_pilot_v1：开发集推理、清单与抽帧探索','',
      '模型qwen3.6-plus-2026-04-02。仅vsi_v2开发集265题；分数0–100。试跑20题已包含在内，不重复调用。两组历史对照不计本次费用。','',
      '| 条件 | 距离83题 | 尺寸108题 | 面积14题 | 计数60题 | 合计265题 |',
      '|---|---:|---:|---:|---:|---:|']
    for c in ALL_CONDITIONS:lines.append('| '+LABELS[c]+' | '+' | '.join(f'{100*d[t]["conditions"][c]:.2f}' for t in (*i.TASKS,'all'))+' |')
    lines+=['','| 合计配对比较 | 差值 | 按题95% CI | 按场景95% CI | 开发门槛 |','|---|---:|---|---|---|']
    for name,c in d['all']['comparisons'].items():
        ci=lambda v:f'[{100*v[0]:+.2f}, {100*v[1]:+.2f}]'
        lines.append(f'| {name} | {100*c["difference"]:+.2f} | {ci(c["ci95"])} | {ci(c["scene_ci95"])} | {"值得带去新数据确证" if c["passes"] else "不通过"} |')
    lines+=['','交互为[(TH+L)−TH]−[(R+L)−R_G32]。门槛：265题合计提高≥3分，且按题CI下限>0。**这是开发探索，未作多重比较校正，不能当作确证。**','',
      '| 条件 | 平均输入token | 平均输出token | 思考token | 回答token | 单题已知成本¥ | 无法解析 | 截断 | 链路失败 |',
      '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def show(r):return f'{r["mean"]:.2f}' if r['mean'] is not None else '未知'
    for c,r in tokens.items():
        lines.append(f'| {LABELS[c]} | {show(r["input_tokens"])} | {show(r["completion_tokens"])} | {show(r["reasoning_tokens"])} | {show(r["answer_tokens"])} | {r["mean_cost_cny"]:.6f} | {r["unparseable"]} | {r["truncated"]} | {r["transport_failure"]} |')
    lines+=['',f'本次{b["attempts_started"]}次尝试；已知usage估价¥{b["known_settled_cny"]:.6f}，未知预留¥{b["uncertain_reserve_cny"]:.6f}，预算占用¥{b["budget_exposure_cny"]:.6f}/¥30。不是控制台实际扣费。',
      '输出token已包含思考token；拆分只用服务端明细，不从文字长度估计。均值的已知分母、尝试成本和缺失项见scores.json。历史对照单题费用仅展示原usage，不计本轮花费。','',
      '## 按题型的固定比较','', '| 题型 | 比较 | 差值 | 按题95% CI | 按场景95% CI |','|---|---|---:|---|---|']
    for task in i.TASKS:
        for name,c in d[task]['comparisons'].items():
            lines.append(f'| {TASK_LABELS[task]} | {name} | {100*c["difference"]:+.2f} | {ci(c["ci95"])} | {ci(c["scene_ci95"])} |')
    lines+=['','分型结果仅描述；无法解析按原官方规则计0，截断按最终content评分并单列，链路终结失败以空答案计0；未按答案正确性排除。每种条件分母均265。',
      '原提示词未增加解释要求；没有从reasoning_content提取最终答案。模型返回版本：'+', '.join(scores['returned_models'])+'。',
      '局限：开发题和历史对照来自已有探索；历史对照运行时间不同；TH/TH+L同时增加最终回答上限，不能把收益全归因于纯思考开关；面积只有14题；未进行多重比较校正。',
      '输入/清单/图片哈希与原实验一致性见freeze.json、input_manifest.json；U64只改变帧数。所有请求、失败、思考文本及usage保留。',
      '官方计费与参数依据：[模型规格](https://help.aliyun.com/zh/model-studio/qwen3-6-plus)、[Chat Completions说明](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)。']
    return '\n'.join(lines)+'\n'


def analyze():
    plan=i.load_plan(False)
    closure=i.read(OUT/'RUN_CLOSED.json')
    if closure['reason']!='all_1060_cells_terminal':raise ValueError('Incomplete run cannot be scored as full development evaluation')
    for p,h in closure['records'].items():
        if i.sha(p)!=h:raise ValueError('Closed runtime record changed')
    for p,h in i.read(OUT/'analysis_manifest.json')['sources'].items():
        if i.sha(p)!=h:raise ValueError('Analysis source changed')
    selection=i.read(OUT/'selection.json'); ids=set(selection['all_ids'])
    q={r['id']:r for r in i.read(i.LOCAL/'questions.json')}
    import pyarrow.parquet as pq
    with (ROOT/'results/vsi_v2/local_data/test_pruned.parquet').open('rb') as stream:
        ref=pq.read_table(stream,columns=['id','scene_name','question_type','ground_truth'],filters=[('id','in',sorted(ids))]).to_pylist()
    if len(ref)!=265 or {r['id'] for r in ref}!=ids:raise ValueError('Reference scope mismatch')
    refs={r['id']:r for r in ref}
    baseline=i.read(ROOT/'results/vsi_v3/paired_scores.json')['R_G32']
    listing=i.read(ROOT/'results/vsi_objlist_v1/paired_scores.json')['q36_RL']
    historical={'R_G32':{r['qid']:r for r in baseline if r['qid'] in ids},'RL':{r['qid']:r for r in listing if r['qid'] in ids}}
    new={(c['qid'],c['config']):i.read(runtime.PRIVATE/'responses'/f'{c["cell_id"]}.json') for c in plan['cells']}
    rows=[]
    for qid in selection['all_ids']:
        question=q[qid];target=refs[qid]
        if (target['scene_name'],target['question_type'])!=(question['scene_name'],question['question_type']):raise ValueError('Reference identity mismatch')
        conditions={}
        for c in ALL_CONDITIONS:
            r=historical[c][qid] if c in historical else new[qid,c]
            if (r['scene_id'],r['question_type'])!=(question['scene_name'],question['question_type']):raise ValueError('Result identity mismatch')
            if c in historical:
                # Historical paired scores may omit finish_reason; recover it from the original response, not a fresh call.
                folder=ROOT/('results/vsi_v3/local_data/experiment/runtime/responses' if c=='R_G32' else 'results/vsi_objlist_v1/local_data/runtime/responses')
                cell_id=f'test_R_G32_{question["scene_name"]}_{qid}' if c=='R_G32' else f'stage1_q36_RL_{question["scene_name"]}_{qid}'
                original=i.read(folder/(cell_id+'.json'))
                if original.get('answer')!=r['answer']:raise ValueError('Historical answer mismatch')
                r=original
            status=r.get('status','ok');answer=(r.get('answer') or '') if status=='ok' else ''
            conditions[c]=dict(answer=answer,status=status,usage=r.get('usage'),finish_reason=r.get('finish_reason'),
                token_breakdown=r.get('token_breakdown') or runtime.output_tokens(r.get('usage'),False,r.get('reasoning_content')),
                parse_valid=scoring.parsed_answer(answer,question['question_type']) is not None,
                score=scoring.score(answer,question['question_type'],target['ground_truth']))
        rows.append(dict(qid=qid,scene_id=question['scene_name'],question_type=question['question_type'],conditions=conditions))
    attempts=[i.read(p) for p in (runtime.PRIVATE/'attempts').glob('*.json')]
    scores=dict(by_task=describe(rows),tokens=token_summary(rows,attempts),budget=i.read(runtime.PRIVATE/'budget_ledger.json'),
                returned_models=sorted({a.get('returned_model') for a in attempts if a.get('returned_model')}),
                seed=0,bootstrap_reps=1000,development_only=True,official_commit=scoring.OFFICIAL_COMMIT)
    i.save(OUT/'paired_scores.json',rows);i.save(OUT/'scores.json',scores);i.text(OUT/'README.md',report(scores))
    i.save(OUT/'RESULTS.sha256.json',{n:i.sha(OUT/n) for n in ('paired_scores.json','scores.json','README.md')})
    return scores


if __name__=='__main__':analyze()
