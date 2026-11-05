"""Score the registered GPT-4o test stages and frozen Qwen controls offline."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from decimal import Decimal
import json
from pathlib import Path

import numpy as np
from scipy.stats import norm
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests

import analysis_v2_analysis as metrics
import factors_v1_experiment as qwen_experiment


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_v1'
QWEN = ROOT / 'results/factors_v1'
REFERENCE = ROOT / 'results/baseline_v1/eval_set.json'
MODEL = 'gpt-4o-2024-08-06'
QWEN_MODEL = 'qwen3-vl-plus'
CONDITIONS = ('M_N_4', 'U_N_4', 'M_N_8', 'U_N_8')
OPTIONAL = 'M_B_4'
QUESTIONS = 500


def terminal_records(load_plan, output):
    """Refuse to score until the mandatory run is complete and settled."""
    starts = {p.name for p in (output / 'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (output / 'attempts').glob('*.json')}
    if starts != attempts:
        raise ValueError('Attempt ledger has unresolved or unregistered records')
    rows = []
    identities = {}

    def load_stage(stage, conditions, require_complete):
        plan = load_plan(stage)
        cells = plan['cells']
        if len(cells) != QUESTIONS * len(conditions) or len({c['cell_id'] for c in cells}) != len(cells):
            raise ValueError(f'Unexpected frozen cell count for {stage}')
        if Counter(c['config'] for c in cells) != {c: QUESTIONS for c in conditions}:
            raise ValueError(f'Unexpected frozen conditions for {stage}')
        for condition in conditions:
            keys = {metrics.row_key(c) for c in cells if c['config'] == condition}
            if len(keys) != QUESTIONS:
                raise ValueError(f'Duplicate frozen question in {condition}')
            identities[condition] = keys
        for cell in cells:
            path = output / 'responses' / f"{cell['cell_id']}.json"
            if not path.is_file():
                if require_complete:
                    raise ValueError(f'Test stage not complete: {path.name}')
                continue
            row = metrics.read(path)
            if any(row.get(field) != cell[field]
                   for field in ('cell_id', 'stage', 'config', 'scene_id', 'qid', 'cell_sha256')):
                raise ValueError(f'Response does not match frozen cell: {path.name}')
            if row.get('status') not in ('ok', 'transport_failure'):
                raise ValueError(f'Nonterminal response: {path.name}')
            if row['status'] == 'ok' and (row.get('model') != MODEL or not isinstance(row.get('answer'), str)):
                raise ValueError(f'Unexpected model or unparsed answer: {path.name}')
            rows.append((cell, row, path))

    load_stage('4', CONDITIONS[:2], True)
    load_stage('8', CONDITIONS[2:], True)
    optional_path = output / 'checkpoint_bev.json'
    if not optional_path.is_file():
        raise ValueError('Optional stage must be explicitly skipped, completed or budget-stopped before scoring')
    optional = metrics.read(optional_path)
    if not optional.get('skipped'):
        if not optional.get('complete') and not optional.get('stop_reason'):
            raise ValueError('Optional stage is not terminal')
        load_stage('bev', (OPTIONAL,), bool(optional.get('complete')))
    first = identities[CONDITIONS[0]]
    if any(ids != first for ids in identities.values()):
        raise ValueError('Frozen question sets differ between conditions')
    return rows, first, optional


def load_rows(records, identities):
    """Read references only after the caller has validated all mandatory responses."""
    source_hashes = metrics.read(QWEN / 'scoring_manifest.json')['sources']
    if metrics.sha(REFERENCE) != source_hashes[str(REFERENCE)]:
        raise ValueError('Frozen ScanQA reference checksum changed')
    cases = metrics.unique_index(metrics.read(REFERENCE), 'frozen ScanQA questions')
    if set(cases) != identities:
        raise ValueError('References and GPT-4o test question identities differ')
    plan = qwen_experiment.validate()
    qwen_cells = {}
    evaluated = (*CONDITIONS, OPTIONAL) if any(c['config'] == OPTIONAL for c, _, _ in records) else CONDITIONS
    for condition in evaluated:
        index = metrics.unique_index((c for c in plan['cells'] if c['config'] == condition), condition)
        if set(index) != identities:
            raise ValueError(f'Qwen question identities differ in {condition}')
        qwen_cells[condition] = index

    rows = {'gpt4o': defaultdict(list), 'qwen': defaultdict(list)}
    exclusions = []

    def add(model, cell, response, path):
        case = cases[metrics.row_key(cell)]
        if qwen_experiment.baseline.prompt(case, 'P') != cell['prompt']:
            raise ValueError('Prompt differs from the registered construction')
        if response['status'] == 'transport_failure':
            exclusions.append(dict(model=model, config=cell['config'], scene_id=cell['scene_id'],
                                   qid=cell['qid'], status='transport_failure', source=str(path)))
        else:
            rows[model][cell['config']].append(metrics.analysis_row(case, response, path))

    for cell, response, path in records:
        condition = cell['config']
        if condition in qwen_cells:
            old = qwen_cells[condition][metrics.row_key(cell)]
            if any(cell[field] != old[field] for field in ('prompt', 'images', 'image_sha256')):
                raise ValueError(f"Paired prompt or images differ: {cell['cell_id']}")
        add('gpt4o', cell, response, path)
    for cells in qwen_cells.values():
        for cell in cells.values():
            path = QWEN / 'responses' / f"{cell['cell_id']}.json"
            response = metrics.read(path)
            if any(response.get(field) != cell[field]
                   for field in ('cell_id', 'config', 'scene_id', 'qid', 'cell_sha256')):
                raise ValueError(f'Frozen Qwen response mismatch: {path.name}')
            add('qwen', cell, response, path)
    return rows, exclusions


@contextmanager
def official_scorer(output):
    previous = metrics.OUT
    metrics.OUT = output
    try:
        with metrics.OfficialScorer() as scorer:
            yield scorer
    finally:
        metrics.OUT = previous


def estimate_pair(old, new, scorer):
    old, new = metrics.align_rows(old, new)
    if not old:
        return {'n': 0, 'reason': 'no common successful questions'}
    metrics.assert_paired(old, new)
    p, q = scorer.point(old), scorer.point(new)
    pair = metrics.paired_binary(old, new, 'strict_em')
    samples = metrics.resample_indices(len(old), resamples=1000, seed=0)
    interval = metrics.paired_scalar_bootstrap([r['strict_em'] for r in old],
                                               [r['strict_em'] for r in new], samples)
    return dict(n=len(old), old=p, new=q, delta={name: q[name] - value for name, value in p.items()},
                strict_em_ci95=interval['delta'], mcnemar=pair, bootstrap=dict(seed=0, resamples=1000),
                old_usage=metrics.usage_summary(old), new_usage=metrics.usage_summary(new))


def estimate_gee(rows):
    """Fit complete question blocks; Qwen, unmarked and 4 frames are references."""
    arms = [(model, condition) for model in ('qwen', 'gpt4o') for condition in CONDITIONS]
    indexed = {arm: metrics.unique_index(rows[arm[0]].get(arm[1], []), str(arm)) for arm in arms}
    keys = sorted(set.intersection(*(set(v) for v in indexed.values())))
    if len(keys) < 2:
        return dict(n_questions=len(keys), status='not_estimable', reason='fewer than two complete question clusters')
    design, outcomes, groups = [], [], []
    for cluster, key in enumerate(keys):
        for model, condition in arms:
            m, mark, eight = int(model == 'gpt4o'), int(condition.startswith('M_')), int(condition.endswith('_8'))
            design.append([1, m, mark, eight, m * mark, m * eight, mark * eight, m * mark * eight])
            outcomes.append(indexed[(model, condition)][key]['strict_em'])
            groups.append(cluster)
    base = dict(n_questions=len(keys), n_rows=len(outcomes), reference={'model': QWEN_MODEL, 'markers': False,
                 'frames': 4}, cluster='question', correlation='exchangeable', covariance='robust')
    # The full three-way model is saturated across eight design cells.
    if any(len(set(outcomes[i::8])) < 2 for i in range(8)):
        return dict(base, status='not_estimable', reason='at least one design cell has complete separation')
    fit = sm.GEE(outcomes, np.asarray(design, dtype=float), groups, family=sm.families.Binomial(),
                 cov_struct=sm.cov_struct.Exchangeable()).fit(cov_type='robust')
    beta, covariance = np.asarray(fit.params), np.asarray(fit.cov_params())
    if not fit.converged or not np.isfinite(beta).all() or not np.isfinite(covariance).all():
        return dict(base, status='not_estimable', reason='GEE failed to converge with finite covariance')

    def contrast(weights):
        log_or = float(weights @ beta)
        se = float(np.sqrt(max(0., weights @ covariance @ weights)))
        critical = norm.ppf(.975)
        return dict(log_or=log_or, odds_ratio=float(np.exp(log_or)),
                    ci95=np.exp([log_or - critical * se, log_or + critical * se]).tolist(),
                    p=float(2 * norm.sf(abs(log_or / se))) if se else None)

    basis = np.eye(8)
    names = ('intercept', 'model', 'markers', 'frames_8', 'model_x_markers', 'model_x_frames_8',
             'markers_x_frames_8', 'model_x_markers_x_frames_8')
    return dict(base, status='ok', model_x_markers=contrast(basis[4]),
                model_x_markers_at_8=contrast(basis[4] + basis[7]),
                coefficients={name: contrast(weights) for name, weights in zip(names, basis, strict=True)})


def cost_and_models(output):
    ledger = metrics.read(output / 'budget_ledger.json')
    rate_in = Decimal(str(ledger['input_usd_per_million']))
    rate_out = Decimal(str(ledger['output_usd_per_million']))
    if (rate_in, rate_out) != (Decimal('2.50'), Decimal('10.00')):
        raise ValueError('Cost ledger has unexpected registered prices')
    costs = defaultdict(Decimal)
    observed_models, fingerprints = Counter(), Counter()
    for path in (output / 'attempts').glob('*.json'):
        attempt = metrics.read(path)
        body = attempt.get('response_json') or {}
        if not isinstance(body, dict):
            body = {}
        usage = attempt.get('usage') or body.get('usage')
        if isinstance(usage, dict) and 'prompt_tokens' in usage and 'completion_tokens' in usage:
            costs[(attempt['stage'], attempt['config'])] += (rate_in * usage['prompt_tokens'] +
                                      rate_out * usage['completion_tokens']) / Decimal(1_000_000)
        model = attempt.get('model') or body.get('model')
        if model:
            observed_models[model] += 1
            fingerprints[attempt.get('system_fingerprint') or body.get('system_fingerprint')] += 1
    summed = sum(costs.values(), Decimal(0))
    if abs(summed - Decimal(str(ledger['spent_usd']))) > Decimal('0.000001'):
        raise ValueError('Recorded attempt costs do not match the budget ledger')
    known = {fp: n for fp, n in sorted(fingerprints.items(), key=lambda item: item[0] or '') if fp is not None}
    return dict(ledger=ledger, total_usage_cost_usd=float(summed), models=dict(observed_models),
                fingerprints=known, missing_fingerprint=fingerprints[None],
                fingerprint_changed=len(known) > 1 if known else None,
                cost_by_stage_condition={f'{stage}/{name}': float(value) for (stage, name), value in sorted(costs.items())})


def analyze(raw, scorer, costs):
    rows = {model: {condition: metrics.score_binary(records, scorer.clean_answer, scorer.answer_match)
                    for condition, records in arms.items()} for model, arms in raw.items()}
    hypotheses = {}
    for name, frame in (('H1', 4), ('H2', 8)):
        hypotheses[name] = estimate_pair(rows['gpt4o'].get(f'U_N_{frame}', []),
                                         rows['gpt4o'].get(f'M_N_{frame}', []), scorer)
    p_values = [hypotheses[h].get('mcnemar', {}).get('mcnemar_exact_two_sided_p', 1.) for h in ('H1', 'H2')]
    adjusted = multipletests(p_values, alpha=.05, method='holm')[1]
    for name, p in zip(('H1', 'H2'), adjusted, strict=True):
        hypotheses[name]['holm_p'] = float(p) if hypotheses[name]['n'] else None
    hypotheses['H3'] = estimate_gee(rows)
    conditions = {}
    for condition in (*CONDITIONS, OPTIONAL):
        records = rows['gpt4o'].get(condition, [])
        phase = 'bev' if condition == OPTIONAL else condition.rsplit('_', 1)[1]
        cost = costs['cost_by_stage_condition'].get(f'{phase}/{condition}', 0.)
        conditions[condition] = dict(n=len(records), metrics=scorer.point(records) if records else None,
                                     usage=metrics.usage_summary(records), cost_usd=cost)
    paired_conditions = (*CONDITIONS, OPTIONAL) if OPTIONAL in rows['qwen'] else CONDITIONS
    cross_model = {c: estimate_pair(rows['qwen'].get(c, []), rows['gpt4o'].get(c, []), scorer) for c in paired_conditions}
    return dict(conditions=conditions, hypotheses=hypotheses, cross_model=cross_model, billing=costs,
                pairing='successful intersection per pair; complete eight-arm questions for H3',
                marker_contrast='marked minus unmarked', cross_model_contrast='GPT-4o minus Qwen',
                metrics=metrics.METRIC_NOTES)


def format_readme(report, optional, exclusions):
    def num(value, places=4):
        return '—' if value is None else f'{value:.{places}f}'

    def percent(value):
        return f'{100 * value:.2f}%' if value is not None else '—'

    def pp(value):
        return f'{100 * value:+.2f}'

    lines = ['# gpt4o_v1', '', f'固定快照 `{MODEL}`，与 factors_v1 使用同一批 ScanQA 测试题。', '',
             '| 条件 | 成功题数 | 严格 EM | ROUGE-L | CIDEr | 平均输入 token | 用量估价 USD |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for condition, r in report['conditions'].items():
        m = r['metrics'] or {}
        lines.append(f"| `{condition}` | {r['n']} | {percent(m.get('strict_em'))} | {num(m.get('ROUGE_L'))} | "
                     f"{num(m.get('CIDEr'))} | {num(r['usage']['average_input_tokens'], 1)} | {r['cost_usd']:.4f} |")
    lines += ['', '| 假设 | 配对题数 | 严格 EM 差（百分点）与 95% CI | Holm p | ROUGE-L 差 | CIDEr 差 |',
              '|---|---:|---:|---:|---:|---:|']
    for name, frame in (('H1', 4), ('H2', 8)):
        r = report['hypotheses'][name]
        if r['n']:
            lo, hi = map(pp, r['strict_em_ci95'])
            d = r['delta']
            lines.append(f"| {name}（{frame} 帧，有编号 − 去编号） | {r['n']} | {pp(d['strict_em'])} [{lo}, {hi}] | "
                         f"{num(r['holm_p'])} | {d['ROUGE_L']:+.4f} | {d['CIDEr']:+.4f} |")
        else:
            lines.append(f'| {name}（{frame} 帧） | 0 | — | — | — | — |')
    h3 = report['hypotheses']['H3']
    if h3['status'] == 'ok':
        term = h3['model_x_markers']
        lo, hi = map(num, term['ci95'])
        lines += ['', f"H3 模型 × 编号（4 帧参照）基于 {h3['n_questions']} 道完整配对题，"
                  f"OR {num(term['odds_ratio'])}，95% CI [{lo}, {hi}]，p = {num(term['p'])}。"]
    else:
        lines += ['', f"H3 不可估计（{h3['n_questions']} 道完整配对题，{h3['reason']}）。"]
    lines += ['', '| 同题同条件 | 配对题数 | 严格 EM GPT-4o / Qwen | ROUGE-L GPT-4o / Qwen | CIDEr GPT-4o / Qwen |',
              '|---|---:|---:|---:|---:|']
    for name, r in report['cross_model'].items():
        if r['n']:
            g, q = r['new'], r['old']
            lines.append(f"| `{name}` | {r['n']} | {percent(g['strict_em'])} / {percent(q['strict_em'])} | "
                         f"{num(g['ROUGE_L'])} / {num(q['ROUGE_L'])} | {num(g['CIDEr'])} / {num(q['CIDEr'])} |")
        else:
            lines.append(f'| `{name}` | 0 | — | — | — |')
    billing = report['billing']
    if optional.get('skipped'):
        lines += ['', '`M_B_4` 已按预算规则跳过。']
    elif not optional.get('complete'):
        lines += ['', '`M_B_4` 在预算停止时未全部结束，表中为已完成子集的描述性评分。']
    observed = ', '.join(f'`{x}`' for x in billing['models']) or '无记录'
    fingerprints = ', '.join(f'`{x}`' for x in billing['fingerprints']) or '无记录'
    change = {True: '观察到变化', False: '有值记录中只出现一个值', None: '无法判断'}[billing['fingerprint_changed']]
    lines += ['', f"累计已知用量估价 **${billing['total_usage_cost_usd']:.4f}**（含开发集试跑），"
              f"不确定费用预留 ${billing['ledger']['uncertain_reserve_usd']:.4f}。返回 model 为 {observed}。"
              f"system_fingerprint {change}（{fingerprints}，缺失 {billing['missing_fingerprint']} 条）。", '',
              f'链路失败记录共 {len(exclusions)} 条，按涉及条件排除。逐题配对 bootstrap 使用 1,000 次重采样（种子 0），'
              'H1、H2 的双侧精确 McNemar p 值一起做 Holm 校正。BLEU、METEOR、官方及修正版 EM@1 见 [完整评分](scores.json)。'
              '失败记录见 [排除清单](exclusions.json)。']
    return '\n'.join(lines) + '\n'


def score():
    from gpt4o_v1_inputs import load_plan

    records, identities, optional = terminal_records(load_plan, OUT)
    raw, exclusions = load_rows(records, identities)
    costs = cost_and_models(OUT)
    with official_scorer(OUT) as scorer:
        report = analyze(raw, scorer, costs)
    report['optional_checkpoint'] = optional
    report['preregistration_sha256'] = metrics.sha(OUT / 'PREREGISTRATION.md')
    readme = format_readme(report, optional, exclusions)
    artifacts = {'scores.json': json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                 'exclusions.json': json.dumps(exclusions, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                 'README.md': readme}
    for name, content in artifacts.items():
        path = OUT / name
        if path.exists() and path.read_text(encoding='utf-8') != content:
            raise FileExistsError(f'Existing analysis output differs: {path}')
    for name, content in artifacts.items():
        path = OUT / name
        if not path.exists():
            with path.open('x', encoding='utf-8') as stream:
                stream.write(content)
    print(readme, flush=True)


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    score()
