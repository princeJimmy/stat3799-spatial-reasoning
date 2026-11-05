"""Frozen VSI analysis. References are opened only after every test cell terminates."""
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

import vsi_v1_inputs as i
import vsi_v1_runtime as r
import vsi_v1_scoring as s

OUT = i.OUT
PRIMARY = ('markers_mean', 'bev_mean', 'frames_4_vs_32_mean')


def contrasts():
    """Same contrasts and signs as factors_v1_analysis.contrasts, no scoring imports."""
    result, markers, bev, fewer = {}, [], [], []
    for n in (32, 8, 4):
        m, b = (f'U_N_{n}', f'M_N_{n}', 1), (f'M_N_{n}', f'M_B_{n}', 1)
        result[f'markers_{n}'], result[f'bev_{n}'] = [m], [b]
        markers.append(m)
        bev.append(b)
    result.update(markers_mean=markers, bev_mean=bev)
    for column in ('M_B', 'M_N', 'U_N'):
        for n in (8, 4):
            term = (f'{column}_32', f'{column}_{n}', 1)
            result[f'frames_{column}_{n}_vs_32'] = [term]
            if n == 4:
                fewer.append(term)
    result['frames_4_vs_32_mean'] = fewer
    for factor, pairs in (('markers', markers), ('bev', bev)):
        for n, term in zip((8, 4), pairs[1:], strict=True):
            result[f'{factor}_interaction_{n}_vs_32'] = [term, (*pairs[0][:2], -1)]
    result['visual_vs_text'] = [('T_0', 'M_B_32', 1)]
    return result


def freeze():
    # Byte hashing is offline provenance; no parquet fields are parsed here.
    files = [Path(__file__).resolve(), i.ROOT/'vsi_v1_scoring.py',
             i.ROOT/'test_vsi_v1_analysis.py', i.ROOT/'test_vsi_v1_scoring.py',
             i.f.PARQUET, i.LOCAL/'official_vsibench_utils.py']
    i.save(OUT/'analysis_manifest.json', dict(sources={str(p):i.sha(p) for p in files},
        bootstrap=1000, permutations=10000, seed=0, primary=list(PRIMARY),
        reference_access='Only analysis after all registered test cells are terminal.'))


def terminal_records():
    plan = i.load_plan('test')
    starts = {p.name for p in (r.PRIVATE/'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (r.PRIVATE/'attempts').glob('*.json')}
    if starts != attempts:
        raise ValueError('Unresolved attempt ledger; references remain closed')
    expected = {c['cell_id'] for c in plan['cells']}
    actual = {p.stem for p in (r.PRIVATE/'responses').glob('test_*.json')}
    if expected != actual:
        raise ValueError('All registered test cells must terminate before reference access')
    records = []
    for cell in plan['cells']:
        if r.engine.state(cell) not in ('ok', 'transport_failure'):
            raise ValueError('Nonterminal or inconsistent cell; references remain closed')
        row = i.read(r.PRIVATE/'responses'/f'{cell["cell_id"]}.json')
        if any(row.get(k) != cell[k] for k in ('cell_sha256','scene_id','qid','config')):
            raise ValueError('Response identity mismatch')
        records.append((cell,row))
    return records


def reference_rows():
    import pyarrow.parquet as pq
    return pq.read_table(i.f.PARQUET, columns=['id','dataset','scene_name','question_type','ground_truth']).to_pylist()


def load_scored():
    records = terminal_records()  # Must precede ANY reference read.
    for path, digest in i.read(OUT/'analysis_manifest.json')['sources'].items():
        if i.sha(path) != digest:
            raise ValueError('Frozen scoring source changed')
    refs = {row['id']:row for row in reference_rows()}
    questions = {row['id']:row for row in i.read(i.LOCAL/'questions.json')['test']}
    scored = {c:{} for c in i.CONDITIONS}
    excluded = []
    for cell, row in records:
        qid = cell['qid']
        ref = refs[qid]
        if (ref['dataset'],ref['scene_name'],ref['question_type']) != ('scannet',cell['scene_id'],cell['question_type']):
            raise ValueError('Reference identity mismatch')
        if row['status'] != 'ok':
            excluded.append(dict(cell_id=cell['cell_id'],qid=qid,config=cell['config'],status=row['status']))
            continue
        answer = row.get('answer') or ''
        value = s.score(answer,cell['question_type'],ref['ground_truth'])
        if not np.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('Official scorer produced a nonfinite/out-of-range score')
        scored[cell['config']][qid] = dict(qid=qid,scene_id=cell['scene_id'],question_type=cell['question_type'],
            task=cell['task'],score=value,answer=answer,usage=row.get('usage'),latency_seconds=row.get('latency_seconds'),
            parse_valid=s.parsed_answer(answer,cell['question_type'],questions[qid]['options']) is not None)
    return scored,excluded


def mean(values):
    return float(np.mean(values)) if len(values) else None


def interval(values):
    return [float(x) for x in np.percentile(values,[2.5,97.5])]


def inference(values, scenes=None, *, permutations=True):
    values = np.asarray(values, dtype=float)
    if not len(values):
        return dict(n=0,difference=None,ci95=None,p=None,scene_ci95=None)
    rng = np.random.default_rng(0)
    samples = values[rng.integers(0,len(values),size=(1000,len(values)))].mean(axis=1)
    point = float(values.mean())
    pvalue = None
    if permutations:
        rng = np.random.default_rng(0)
        extreme = 0
        for _ in range(100):
            signs = rng.integers(0,2,size=(100,len(values)))*2-1
            extreme += int((abs((signs*values).mean(axis=1)) >= abs(point)-1e-12).sum())
        pvalue = (extreme+1)/10001
    scene_ci = None
    if scenes is not None:
        groups = defaultdict(list)
        for scene,v in zip(scenes,values,strict=True):
            groups[scene].append(v)
        # Resample scenes, retaining every question within each drawn scene.
        arrays = [np.asarray(groups[k]) for k in sorted(groups)]
        sums, sizes = np.array([x.sum() for x in arrays]), np.array([len(x) for x in arrays])
        indices = np.random.default_rng(0).integers(0,len(arrays),size=(1000,len(arrays)))
        scene_ci = interval(sums[indices].sum(axis=1)/sizes[indices].sum(axis=1))
    return dict(n=len(values),difference=point,ci95=interval(samples),p=pvalue,scene_ci95=scene_ci)


def compare(scored, terms, *, restrict=None, permutations=True):
    arms = sorted({c for a,b,_ in terms for c in (a,b)})
    ids = set.intersection(*(set(scored[c]) for c in arms))
    if restrict is not None:
        ids &= set(restrict)
    ids = sorted(ids)
    divisor = len(terms) if all(w==1 for _,_,w in terms) else 1
    deltas = [sum(w*(scored[b][qid]['score']-scored[a][qid]['score']) for a,b,w in terms)/divisor for qid in ids]
    scenes = [scored[arms[0]][qid]['scene_id'] for qid in ids]
    result = inference(deltas,scenes,permutations=permutations)
    result.update(arms=arms,terms=terms,paired_ids=ids)
    return result


def holm(pvalues):
    order = sorted(range(len(pvalues)),key=lambda j:pvalues[j])
    result, last = [None]*len(pvalues), 0
    for rank,index in enumerate(order):
        last = max(last,min(1.,pvalues[index]*(len(order)-rank)))
        result[index] = last
    return result


def condition_summary(rows):
    rows = list(rows.values())
    mc = [row['score'] for row in rows if s.is_mc(row['question_type'])]
    na = [row['score'] for row in rows if not s.is_mc(row['question_type'])]
    usages = [row['usage'] for row in rows if row['usage']]
    return dict(n=len(rows),micro_score=mean([row['score'] for row in rows]),
        official_macro=s.macro_score(rows),mc_accuracy=mean(mc),mc_n=len(mc),na_mra=mean(na),na_n=len(na),
        invalid_outputs=sum(not row['parse_valid'] for row in rows),
        mean_prompt_tokens=mean([u['prompt_tokens'] for u in usages]),
        mean_completion_tokens=mean([u['completion_tokens'] for u in usages]),
        mean_latency_seconds=mean([row['latency_seconds'] for row in rows if row['latency_seconds'] is not None]))


def usage_report():
    attempts = [i.read(p) for p in (r.PRIVATE/'attempts').glob('*.json')]
    usage = [a['usage'] for a in attempts if a.get('usage')]
    return dict(ledger=i.read(r.PRIVATE/'budget_ledger.json'),attempts=len(attempts),
        retries=sum(a['attempt']>1 for a in attempts),timeouts=sum('Timeout' in a.get('error_type','') for a in attempts),
        http_status=dict(Counter(str(a.get('http_status')) for a in attempts)),
        prompt_tokens=sum(u['prompt_tokens'] for u in usage),completion_tokens=sum(u['completion_tokens'] for u in usage),
        returned_models=sorted({a['response_json']['model'] for a in attempts if isinstance(a.get('response_json'),dict) and a['response_json'].get('model')}))


def analyze():
    scored, excluded = load_scored()
    definitions = contrasts()
    comparisons = {name:compare(scored,terms) for name,terms in definitions.items()}
    adjusted = holm([comparisons[k]['p'] for k in PRIMARY])
    for name,p in zip(PRIMARY,adjusted,strict=True):
        comparisons[name]['p_holm'] = p
    by_task, by_format = {}, {}
    allrows = {qid:row for arm in scored.values() for qid,row in arm.items()}
    for task in sorted({row['task'] for row in allrows.values()}):
        ids = [qid for qid,row in allrows.items() if row['task']==task]
        by_task[task] = {name:compare(scored,definitions[name],restrict=ids,permutations=False) for name in PRIMARY[:2]}
    for mc in (True,False):
        ids = [qid for qid,row in allrows.items() if s.is_mc(row['question_type'])==mc]
        by_format['mc' if mc else 'numerical'] = {name:compare(scored,definitions[name],restrict=ids,permutations=False) for name in PRIMARY}
    result = dict(conditions={c:condition_summary(scored[c]) for c in i.CONDITIONS},
        comparisons=comparisons,by_task=by_task,by_format=by_format,usage=usage_report(),
        scoring_source_commit=s.OFFICIAL_COMMIT,primary_metric='question micro mean; official task macro also reported')
    i.save(OUT/'scores.json',result)
    i.save(OUT/'exclusions.json',dict(cells=excluded,rule='Exclude failed requests only from involving contrasts; keep parse failures as official zero scores.',
        comparisons={k:dict(n=v['n'],included_qids=v['paired_ids']) for k,v in comparisons.items()}))
    i.save(OUT/'paired_scores.json',{c:list(rows.values()) for c,rows in scored.items()})
    write_readme(result,len(excluded))
    return result


def fmt(value):
    return 'NA' if value is None else f'{100*value:.2f}'


def ci(value):
    return 'NA' if value is None else f'[{fmt(value[0])}, {fmt(value[1])}]'


def write_readme(result, excluded):
    lines=['# vsi_v1 结果','', 'Qwen3-VL-Plus；官方 debiased ScanNet 可用493题，10题试跑、483题正式测试。分数以0–100表示，差值为百分点。',
        '总体得分为官方八任务宏平均；逐题均分为预注册主比较指标。', '',
        '| 条件 | 成功题数 | 总体得分 | 逐题均分 | 选择准确率 | 数值MRA | 平均输入token |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for c,v in result['conditions'].items():
        token='NA' if v['mean_prompt_tokens'] is None else f'{v["mean_prompt_tokens"]:.1f}'
        lines.append(f'| {c} | {v["n"]} | {fmt(v["official_macro"]["overall"])} | {fmt(v["micro_score"])} | {fmt(v["mc_accuracy"])} | {fmt(v["na_mra"])} | {token} |')
    lines += ['', '| 主效应 | 配对题数 | 差值 | 95% CI | Holm p |', '|---|---:|---:|---|---:|']
    for name in PRIMARY:
        v=result['comparisons'][name]
        lines.append(f'| {name} | {v["n"]} | {fmt(v["difference"])} | {ci(v["ci95"])} | {v["p_holm"]:.6f} |')
    lines += ['', '| 任务 | 编号差值 [95% CI] | BEV差值 [95% CI] |','|---|---|---|']
    for task,v in result['by_task'].items():
        m,b=v['markers_mean'],v['bev_mean']
        lines.append(f'| {task} | {fmt(m["difference"])} {ci(m["ci95"])} | {fmt(b["difference"])} {ci(b["ci95"])} |')
    gap=result['comparisons']['visual_vs_text']
    lines += ['',f'M_B_32 − T_0 的逐题配对差值为 {fmt(gap["difference"])}，95% CI {ci(gap["ci95"])}（n={gap["n"]}）。',
        '', '## 运行与局限','',
        '去编号自动残留5/1472帧（0.34%）；助手非盲目视40对发现1帧边缘截断编号残留，自动检测未计入。见 marker_qa.md。',
        '来源匹配依据完整ScanNet场景ID；未下载VSI视频核对视角覆盖及视频开头。出现顺序等依赖视频起点/覆盖的任务尤其受此限制。',
        f'最终链路失败 {excluded} 格；仅从涉及该条件的比较中剔除。格式无效保留在分母中，按官方解析评分。',
        '交互作用、按题型和按场景聚类bootstrap结果见 scores.json；完整逐题得分见 paired_scores.json。']
    u=result['usage']; b=u['ledger']
    lines += ['',f'实际请求 {u["attempts"]} 次，重试 {u["retries"]} 次，超时 {u["timeouts"]} 次；输入 {u["prompt_tokens"]:,} tokens、输出 {u["completion_tokens"]:,} tokens。',
        f'usage估算已知费用 ¥{b["known_settled_cny"]:.4f}，未知用量预留 ¥{b["completed_uncertain_reserve_cny"]:.4f}，总预算占用 ¥{b["budget_exposure_cny"]:.4f}。非账单实际扣款。',
        f'返回模型：{", ".join(u["returned_models"])}。']
    with (OUT/'README.md').open('x') as stream:
        stream.write('\n'.join(lines)+'\n')


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('freeze','score'))
    args=p.parse_args()
    freeze() if args.action=='freeze' else analyze()
