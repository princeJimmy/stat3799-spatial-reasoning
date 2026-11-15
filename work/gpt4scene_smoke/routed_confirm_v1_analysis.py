"""Seal reference-free predictions, then score the two holdouts with the frozen official functions."""
from collections import Counter
import hashlib
from pathlib import Path
from statistics import mean

import routed_confirm_v1 as rt
import routed_confirm_v1_inputs as i
from routed_confirm_v1_runtime import PRIVATE
import vsi_v1_scoring as scoring
from vsi_v1_analysis import inference, holm
from vsi_metric_confirm_v2_analysis import fixed_effect

NAMES = {None:'合计', rt.DIST:'距离', rt.ROOM:'房间面积', rt.SIZE:'物体尺寸'}
HYPOTHESES = dict(H1=None, H2=rt.DIST, H3=rt.ROOM, H4=rt.SIZE)


def check_record(row, q, arm):
    if (row['qid'],row['scene_id'],row['question_type'],row['generation'],row['arm']) != (
            q['id'],q['scene_id'],q['task'],i.GEN,arm):
        raise ValueError('Response identity mismatch')
    if len(row['images']) != 32 or i.canonical_sha(row['image_sha256']) != q['ordered_image_hash']:
        raise ValueError('Baseline/list image sequence mismatch')
    if arm == 'R' and row['prompt_sha256'] != q['prompt_sha256']:
        raise ValueError('Baseline prompt mismatch')
    if hashlib.sha256(row['prompt'].encode()).hexdigest() != row['prompt_sha256']:
        raise ValueError('Stored response prompt changed')


def seal():
    selection = i.read(i.OUT/'selection.json')
    closure = i.read(i.OUT/'RUN_CLOSED.json')
    i.verify(closure['record_hashes'])
    new = {}
    plans = {p:i.load_plan(p, False) for p in ('pilot','test')}
    expected_ids = {c['cell_id'] for plan in plans.values() for c in plan['cells']}
    if expected_ids != {p.stem for p in (PRIVATE/'responses').glob('*.json')}:
        raise ValueError('Missing or extra requests')
    for c in plans['test']['cells']:
        path = PRIVATE/'responses'/f'{c["cell_id"]}.json'
        r = i.read(path)
        if i.sha(path) != closure['record_hashes'][str(path)] or r['cell_sha256'] != c['cell_sha256']:
            raise ValueError('Unsealed response')
        new[c['group'],c['qid'],c['arm']] = r
    reusable = i.read(i.OUT/'baseline_index.json')
    pools = i.read(i.OUT/'candidates.json')
    coeff = i.read(i.DEV/'final_coefficients.json')['q36_R_G32']
    out, failures = [], []
    for q in selection['subjects']:
        group, qid, task = q['group'], q['id'], q['task']
        pool = pools[str(qid)]
        if str(qid) in reusable:
            src = reusable[str(qid)]
            i.verify({src['path']:src['sha256']})
            baseline = i.read(src['path'])
        else:
            baseline = new[group,qid,'R']
        check_record(baseline,q,'R')
        listed = new.get((group,qid,'RL'))
        if listed is not None:
            check_record(listed,q,'RL')
        for r in (baseline, listed):
            if r is not None and r['status'] != 'ok':
                failures.append(dict(group=group,qid=qid,arm=r['arm'],status=r['status'],cell_id=r['cell_id']))
        row = dict(group=group,qid=qid,scene=q['scene_id'],task=task,mode=pool['mode'],
                   candidate_count=len(pool['candidates']), answers={}, baseline_cell=baseline['cell_id'],
                   list_cell=listed['cell_id'] if listed else None)
        if baseline['status'] == 'ok':
            raw = baseline['answer'] or ''
            row['answers'] = dict(R=raw, HYB=rt.metric.hybrid_answer(pool['unique'],raw),
                                  A=rt.corrected(raw,task,coeff[task]['coefficient']))
            if task != rt.SIZE or listed['status'] == 'ok':
                trace = rt.route(task,raw,pool,(listed['answer'] or '') if listed else None)
                row['answers']['route'] = trace['answer']
                row['route_trace'] = trace
        out.append(row)
    i.save(i.OUT/'predictions.json',out)
    i.text(i.OUT/'predictions.sha256', i.sha(i.OUT/'predictions.json')+'  predictions.json\n')
    i.save(i.OUT/'exclusions.json',failures)
    return out


def references(predictions):
    import pyarrow.parquet as pq
    p = i.OUT/'predictions.json'
    if i.sha(p) != (i.OUT/'predictions.sha256').read_text().split()[0] or i.read(p) != predictions:
        raise ValueError('Predictions not sealed')
    selection = i.read(i.OUT/'selection.json')
    path = selection['reference_path']
    i.verify({path:selection['reference_sha256']})
    ids = {r['qid'] for r in predictions}
    rows = pq.read_table(path, columns=['id','dataset','scene_name','question_type','ground_truth'],
                         filters=[('id','in',sorted(ids)),('dataset','==','scannet')]).to_pylist()
    if len(rows) != len(ids) or {r['id'] for r in rows} != ids:
        raise ValueError('Reference scope mismatch')
    by_id = {r['id']:r for r in rows}
    for r in predictions:
        ref = by_id[r['qid']]
        if (ref['scene_name'], ref['question_type']) != (r['scene'],r['task']):
            raise ValueError('Reference identity mismatch')
    return by_id


def compare(rows, method='route', baseline='R', permutations=False):
    paired = sorted((r for r in rows if {method,baseline} <= r['scores'].keys()), key=lambda r:r['qid'])
    deltas = [r['scores'][method] - r['scores'][baseline] for r in paired]
    stats = inference(deltas,[r['scene'] for r in paired],permutations=permutations)
    return dict(stats,baseline=mean(r['scores'][baseline] for r in paired) if paired else None,
                method=mean(r['scores'][method] for r in paired) if paired else None,
                eligible=len(rows), paired_ids=[r['qid'] for r in paired], deltas=deltas)


def summarize(rows):
    primary, secondary = {}, {}
    for group in (1,2):
        subset = [r for r in rows if r['group'] == group]
        arms, others, modes = {}, {}, {}
        for h, task in HYPOTHESES.items():
            rr = [r for r in subset if task is None or r['task'] == task]
            arms[h] = compare(rr,permutations=True)
            others[h] = {other:compare(rr,'route',other) for other in ('HYB','A')}
        if any(arms[h]['p'] is None for h in arms):
            raise ValueError('Empty confirmatory hypothesis')
        for h,p in zip(arms,holm([r['p'] for r in arms.values()]),strict=True):
            arms[h]['p_holm'] = p
        distances = [r for r in subset if r['task'] == rt.DIST]
        for mode in ('unique','multiple','unmatched_or_rejected'):
            part = [r for r in distances if r['mode'] == mode]
            modes[mode] = dict(C1=compare(part),oracle=compare(part,'oracle'))
        primary[group] = arms
        secondary[group] = dict(comparators=others,distance_modes=modes,distance_oracle=compare(distances,'oracle'))
    meta = {h:fixed_effect([(str(g),primary[g][h]['deltas']) for g in (1,2)]) for h in HYPOTHESES}
    return dict(primary=primary,secondary=secondary,meta=meta)


def usage():
    attempts = [i.read(p) for p in sorted((PRIVATE/'attempts').glob('*.json'))]
    ledger = i.read(PRIVATE/'budget_ledger.json')
    return dict(known_cny=ledger['known_settled_cny'],unknown_cny=ledger['uncertain_reserve_cny'],
                budget_cny=i.BUDGET,attempts=len(attempts),retries=sum(r['attempt']>1 for r in attempts),
                http_statuses=dict(Counter(str(r.get('http_status')) for r in attempts)),
                input_tokens=sum((r.get('usage') or {}).get('prompt_tokens',0) for r in attempts),
                output_tokens=sum((r.get('usage') or {}).get('completion_tokens',0) for r in attempts),
                returned_models=sorted({r['response_json']['model'] for r in attempts if r['status']=='ok'}),
                pilot=i.read(i.OUT/'pilot_gate.json'))


def points(x, sign=False):
    return '—' if x is None else format(x*100,'+.2f' if sign else '.2f')


def ci(interval):
    return '—' if interval is None else '['+', '.join(points(x) for x in interval)+']'


def markdown(result):
    pr, sec, meta, cost = (result[k] for k in ('primary','secondary','meta','cost'))
    lines = ['# routed_confirm_v1 留出集确证','',
             '主要指标为逐题平均 MRA（0–100）。留出集 1 使用 GPT4Scene 对应的原视频 32 帧，留出集 2 均匀抽 32 帧。','',
             '| 题型 | 留出集 1 配对题数 | 看图 | 路由 | 留出集 2 配对题数 | 看图 | 路由 |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        cells = [NAMES[task]]
        for g in (1,2):
            a = pr[g][h]
            cells += [str(a['n']),points(a['baseline']),points(a['method'])]
        lines.append('| '+' | '.join(cells)+' |')
    lines += ['','| 假设 | 留出集 1 差值 [题级 95% CI] | Holm p | 场景 95% CI | 留出集 2 差值 [题级 95% CI] | Holm p | 场景 95% CI | 固定效应合并 [95% CI] |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        cells = [h+' '+NAMES[task]]
        for g in (1,2):
            a = pr[g][h]
            cells += [points(a['difference'],True)+' '+ci(a['ci95']),format(a['p_holm'],'.4f'),ci(a['scene_ci95'])]
        m = meta[h]
        cells += [points(m['estimate'],True)+' '+ci(m['ci95']) if m['estimable'] else '不可估']
        lines.append('| '+' | '.join(cells)+' |')
    lines += ['','## 次要分析','',
        '| 留出集 | 距离分组 | 配对题数 | 看图 MRA | C1 MRA | 神谕 MRA |','|---|---|---:|---:|---:|---:|']
    for g in (1,2):
        for mode,label in (('unique','唯一匹配'),('multiple','多个分量'),('unmatched_or_rejected','无候选或被拒')):
            a = sec[g]['distance_modes'][mode]
            lines.append(f'| {g} | {label} | {a["C1"]["n"]} | {points(a["C1"]["baseline"])} | {points(a["C1"]["method"])} | {points(a["oracle"]["method"])} |')
        a = sec[g]['distance_oracle']
        lines.append(f'| {g} | 距离合计 | {a["n"]} | {points(a["baseline"])} | {points(pr[g]["H2"]["method"])} | {points(a["method"])} |')
    lines += ['','| 范围 | 留出集 1 路由减 HYB [题级 CI] | 路由减方法 A [题级 CI] | 留出集 2 路由减 HYB [题级 CI] | 路由减方法 A [题级 CI] |','|---|---:|---:|---:|---:|']
    for h,task in HYPOTHESES.items():
        cells = [NAMES[task]]
        for g in (1,2):
            for other in ('HYB','A'):
                a = sec[g]['comparators'][h][other]
                cells.append(points(a['difference'],True)+' '+ci(a['ci95']))
        lines.append('| '+' | '.join(cells)+' |')
    lines += ['', 'HYB 使用唯一匹配的工具值，方法 A 使用开发集的比例校正系数。神谕用参考值挑候选，只表示候选集合的上限。次要分析的场景 CI 与逐题配对 ID 见 scores.json。','',
        '## 调用与数据范围','',
        f'模型 {", ".join(cost["returned_models"])}。复用 310 条旧基线，开发试跑 5 格，正式新跑 221 格。实际 {cost["attempts"]} 次请求，含 {cost["retries"]} 次重试。输入 {cost["input_tokens"]:,}、输出 {cost["output_tokens"]:,} token。已知费用 ¥{cost["known_cny"]:.4f}，未知预留 ¥{cost["unknown_cny"]:.4f}，上限 ¥10。HTTP 状态计数 {cost["http_statuses"]}。正式链路排除 {result["n_excluded_records"]} 条，正式成功返回中无法解析 {result["unparseable_arms"]} 条（看图或加清单，官方评分计入）。',
        '', '两批距离和面积曾用于评估 V_unique。第一批尺寸在旧基线中已评分；第二批尺寸无已知旧评分，历史脚本曾整列载入参考答案。B2 的开发系数来自第一批的选帧方式。历史看图答案和本次新请求的采集时间不同。访问披露及预注册见同目录文件。']
    return '\n'.join(lines)+'\n'


def analyze():
    records = seal()
    refs = references(records)
    pools = i.read(i.OUT/'candidates.json')
    scored = []
    for r in records:
        pred = dict(r['answers'])
        target = refs[r['qid']]['ground_truth']
        if r['task'] == rt.DIST and 'R' in pred:
            pred['oracle'] = rt.fusion.oracle_prediction(pred['R'],pools[str(r['qid'])],float(target))['answer']
        marks = {name:scoring.score(answer,r['task'],target) for name,answer in pred.items()}
        if any(not 0 <= x <= 1 for x in marks.values()):
            raise ValueError('Invalid official score')
        scored.append(dict(group=r['group'],qid=r['qid'],scene=r['scene'],task=r['task'],mode=r['mode'],
                           scores=marks,oracle_answer=pred.get('oracle')))
    result = summarize(scored)
    result.update(cost=usage(),n_excluded_records=len(i.read(i.OUT/'exclusions.json')),
                  unparseable_arms=sum(scoring.parsed_answer(r['answers'][a],r['task']) is None for r in records
                    for a in (('R','route') if r['task']==rt.SIZE else ('R',)) if a in r['answers']))
    i.save(i.OUT/'per_question.json',scored)
    i.save(i.OUT/'scores.json',result)
    i.text(i.OUT/'README.md',markdown(result))


if __name__ == '__main__':
    analyze()
