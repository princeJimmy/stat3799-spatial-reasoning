"""Offline analysis of the registered factors_v1 comparisons."""
import argparse
from collections import Counter
from functools import lru_cache
import hashlib
from pathlib import Path

import numpy as np
from scipy.stats import chi2, norm
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests

import analysis_v2_analysis as metrics
from count_scoring_v2 import score_count
import factors_v1 as factors
import factors_v1_experiment as ex


OUT = ex.OUT
OLD = ex.ROOT / 'results/analysis_v2'
FRAMES = (32, 8, 4)
NAMES = ('strict_em', 'EM1', 'EM1_corrected', 'EM1_refined', 'ROUGE_L', 'CIDEr')
PRIMARY = ('markers_mean', 'bev_mean', 'frames_4_vs_32_mean')
SCORING_PLAN = OUT / 'scoring_manifest.json'
REFERENCE = ex.BASE / 'eval_set.json'
BASELINE = ex.BASE_FINAL / 'scores_P.json'
CONTROL_PLAN = OLD / 'test_request_plan.json'
key = metrics.row_key


def source_files():
    return [Path(__file__).resolve(), ex.ROOT / 'test_factors_v1_analysis.py',
            ex.ROOT / 'analysis_v2_analysis.py', ex.ROOT / 'count_scoring_v2.py',
            ex.ROOT / 'improve_v1_rules.py', ex.plan_path(), ex.plan_path().with_suffix('.sha256.json'),
            REFERENCE, ex.BASE_FINAL / 'eval_set.json', BASELINE, CONTROL_PLAN, CONTROL_PLAN.with_suffix('.sha256.json'),
            *(metrics.UPSTREAM / name for name in ('helper.py', 'box_utils.py', 'eval.py')),
            *(ex.BASE / 'deps/pycocoevalcap' / name for name in metrics.DEPENDENCY_FILES),
            *sorted((OLD / 'responses').glob('test_no_bev_*.json'))]


def freeze():
    """Freeze scoring sources as bytes. References are parsed only after completion."""
    files = source_files()
    if sum(p.name.startswith('test_no_bev_') for p in files) != 500:
        raise ValueError('Expected 500 cached no_bev responses')
    ex.engine.write(SCORING_PLAN, dict(sources={str(p): ex.sha(p) for p in files},
        resamples=1000, seed=0, holm_family=list(PRIMARY),
        aggregate_test='exact question-block sign flip of integer strict EM differences',
        paired_denominator='common successful questions for all arms in each contrast',
        gee_denominator='common successful questions across six cells within each design'))
    return ex.sha(SCORING_PLAN)


def terminal_responses():
    plan = ex.validate()
    if len(plan['cells']) != 3500 or len({c['cell_id'] for c in plan['cells']}) != 3500:
        raise ValueError('Expected 3500 distinct frozen cells')
    starts = {p.name for p in (OUT / 'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (OUT / 'attempts').glob('*.json')}
    if starts != attempts:
        raise ValueError('Attempt ledger has unresolved records')
    paths = {p.stem: p for p in (OUT / 'responses').glob('*.json')}
    if paths.keys() != {c['cell_id'] for c in plan['cells']}:
        raise ValueError('Wait for all registered responses before scoring')
    records = []
    for cell in plan['cells']:
        path = paths[cell['cell_id']]
        row = ex.read(path)
        if any(row.get(k) != cell[k] for k in ('cell_id', 'scene_id', 'qid', 'config', 'cell_sha256')):
            raise ValueError(f'Response does not match frozen cell: {path.name}')
        if row['status'] not in ('ok', 'transport_failure'):
            raise ValueError(f'Nonterminal response: {path.name}')
        records.append((cell, row, path))
    return records


def load_rows(records):
    old = ex.read(CONTROL_PLAN)
    if ex.sha(CONTROL_PLAN) != ex.read(CONTROL_PLAN.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Cached no_bev plan checksum mismatch')
    if ex.sha(REFERENCE) != old['split_sha256'] or ex.sha(REFERENCE) != ex.sha(ex.BASE_FINAL / 'eval_set.json'):
        raise ValueError('Historical test split differs')
    cases = metrics.unique_index(ex.read(REFERENCE), 'frozen test split')
    manifests = ex.prepare.input_manifest()
    baseline = metrics.unique_index(ex.read(BASELINE)['rows'], 'cached P')
    no_bev = metrics.unique_index([c for c in old['cells'] if c['config'] == 'no_bev'], 'cached no_bev')
    if len(cases) != 500 or no_bev.keys() != cases.keys() or not baseline.keys() <= cases.keys():
        raise ValueError('Historical question identities differ')
    coverage = {c: set() for c in factors.NEW}
    raw = {condition: [] for condition in factors.CONDITIONS}
    excluded = []

    def add(condition, case, response, source):
        status = response.get('status') if response else 'missing'
        if status != 'ok':
            excluded.append(dict(config=condition, scene_id=case['scene_id'], qid=case['qid'],
                                 status=status, source=str(source)))
            return
        row = metrics.analysis_row(case, response, source)
        row['latency_seconds'] = response.get('latency_seconds')
        raw[condition].append(row)

    for cell, response, path in records:
        identity = key(cell)
        case = cases[identity]
        condition = cell['config']
        if identity in coverage[condition] or ex.baseline.prompt(case, 'P') != cell['prompt']:
            raise ValueError('Duplicate identity or different frozen prompt')
        coverage[condition].add(identity)
        add(condition, case, response, path)
    if any(ids != cases.keys() for ids in coverage.values()):
        raise ValueError('At least one new condition has a different question set')

    for identity, case in sorted(cases.items()):
        p_images = manifests[identity[0]]['P']
        prompt = ex.baseline.prompt(case, 'P')
        row = baseline.get(identity)
        if row and (row['images'] != p_images or row['generation'] != ex.engine.GEN):
            raise ValueError('Cached P inputs differ from the registered design')
        add('M_B_32', case, dict(row, status='ok') if row else None, BASELINE)
        cell = no_bev[identity]
        if cell['prompt'] != prompt or cell['generation'] != ex.engine.GEN or cell['images'] != factors.images_for(p_images, 'M_N_32'):
            raise ValueError('Cached no_bev inputs differ from the registered design')
        path = OLD / 'responses' / f"{cell['cell_id']}.json"
        response = ex.read(path)
        if key(response) != identity or response.get('cell_sha256') != cell['cell_sha256']:
            raise ValueError(f'Cached no_bev response identity mismatch: {path.name}')
        add('M_N_32', case, response, path)
    return raw, excluded


class ConditionScores:
    def __init__(self, rows, modules):
        helper = modules['helper']
        rows = metrics.score_binary(rows, helper.clean_answer, helper.answer_match)
        self.rows = metrics.unique_index(rows, 'condition')
        for row in self.rows.values():
            if row['question_type'] == '计数':
                row['count_v2'] = score_count(row['answer'], row['ref_captions'])['correct']
        keys = tuple(sorted(self.rows))
        predictions = {str(i): [{'caption': metrics.prediction_clean(self.rows[k]['answer'], helper.clean_answer)}]
                       for i, k in enumerate(keys)}
        references = {str(i): [{'caption': text.replace('\n', ' ').strip()} for text in self.rows[k]['ref_captions']]
                      for i, k in enumerate(keys)}
        tokenizer = modules['tokenizer'].PTBTokenizer()
        pred, refs = tokenizer.tokenize(predictions), tokenizer.tokenize(references)
        self.cider_class = modules['cider_scorer'].CiderScorer
        cooked = self.cider_class(n=4)
        for i in range(len(keys)):
            cooked += pred[str(i)][0], refs[str(i)]
        self.cooked = dict(zip(keys, zip(cooked.ctest, cooked.crefs, strict=True), strict=True))
        rouge = modules['rouge'].Rouge().compute_score(refs, pred)[1]
        for k, score in zip(keys, rouge, strict=True):
            self.rows[k]['ROUGE_L'] = float(score)

    @lru_cache(maxsize=None)
    def point(self, keys):
        rows = [self.rows[k] for k in keys]
        values = {metric: float(np.mean([row[metric] for row in rows])) for metric in NAMES if metric != 'CIDEr'}
        values['CIDEr'] = self.cider(keys)
        counts = [row['count_v2'] for row in rows if 'count_v2' in row]
        if counts:
            values['count_v2'] = float(np.mean(counts))
        usage = metrics.usage_summary(rows)
        times = [row['latency_seconds'] for row in rows if isinstance(row['latency_seconds'], (int, float))]
        usage.update(average_latency_seconds=float(np.mean(times)) if times else None, latency_known_n=len(times))
        return dict(n=len(keys), metrics=values, usage=usage, count_n=len(counts))

    def cider(self, keys):
        scorer = self.cider_class(n=4)
        scorer.ctest, scorer.crefs = map(list, zip(*(self.cooked[k] for k in keys), strict=True))
        return float(scorer.compute_score()[0])

    @lru_cache(maxsize=None)
    def bootstrap(self, keys):
        indices = metrics.resample_indices(len(keys))
        samples = {m: np.asarray([self.rows[k][m] for k in keys])[indices].mean(axis=1)
                   for m in NAMES if m != 'CIDEr'}
        samples['CIDEr'] = np.array([self.cider([keys[i] for i in sample]) for sample in indices])
        count = np.array([self.rows[k]['count_v2'] for k in keys if 'count_v2' in self.rows[k]], dtype=float)
        if count.size:
            samples['count_v2'] = count[metrics.resample_indices(count.size)].mean(axis=1)
        return samples


def contrasts():
    result = {}
    markers, bev, fewer = [], [], []
    for n in FRAMES:
        m = (f'U_N_{n}', f'M_N_{n}', 1)
        b = (f'M_N_{n}', f'M_B_{n}', 1)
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
        for n, term in zip(FRAMES[1:], pairs[1:], strict=True):
            result[f'{factor}_interaction_{n}_vs_32'] = [term, (*pairs[0][:2], -1)]
    return result


def exact_block_p(differences):
    """Enumerate the null via convolution, flipping each question's entire contrast."""
    counts = Counter(abs(int(d)) for d in differences if d)
    probabilities = np.ones(1)
    radius = 0
    for weight, count in counts.items():
        kernel = np.zeros(2 * weight + 1)
        kernel[0] = kernel[-1] = .5
        for _ in range(count):
            probabilities = np.convolve(probabilities, kernel)
        radius += weight * count
    distance = abs(sum(int(d) for d in differences))
    return min(1., float(probabilities[abs(np.arange(-radius, radius + 1)) >= distance].sum()))


def compare(terms, scores, *, bootstrap=True):
    arms = sorted({name for a, b, _ in terms for name in (a, b)})
    keys = tuple(sorted(set.intersection(*(set(scores[a].rows) for a in arms))))
    divisor = len(terms) if all(w == 1 for _, _, w in terms) else 1

    def summarize(subset):
        point = {a: scores[a].point(subset) for a in arms}
        names = list(point[arms[0]]['metrics'])
        delta = {m: sum(w * (point[b]['metrics'][m] - point[a]['metrics'][m]) for a, b, w in terms) / divisor
                 for m in names}
        pairs = [dict(baseline=a, new=b, weight=w, **metrics.paired_binary(
            [scores[a].rows[k] for k in subset], [scores[b].rows[k] for k in subset], 'strict_em')) for a, b, w in terms]
        differences = [sum(w * (scores[b].rows[k]['strict_em'] - scores[a].rows[k]['strict_em']) for a, b, w in terms)
                       for k in subset]
        summary = dict(n=len(subset), arms=point, delta=delta, mcnemar=pairs,
                       exact_p=pairs[0]['mcnemar_exact_two_sided_p'] if len(terms) == 1 else exact_block_p(differences),
                       exact_test='McNemar' if len(terms) == 1 else 'question-block sign flip')
        if bootstrap:
            samples = {a: scores[a].bootstrap(subset) for a in arms}
            summary['delta_ci95'] = {m: metrics.ci95(sum(w * (samples[b][m] - samples[a][m])
                                                for a, b, w in terms) / divisor) for m in names}
        return summary

    if not keys:
        raise ValueError(f'No common successful questions for {terms}')
    result = summarize(keys)
    by_type = {}
    for kind in sorted({scores[arms[0]].rows[k]['question_type'] for k in keys}):
        by_type[kind] = summarize(tuple(k for k in keys if scores[arms[0]].rows[k]['question_type'] == kind))
    return dict(terms=terms, divisor=divisor, **result, by_type=by_type)


def gee(scores, columns, cluster):
    arms = [f'{column}_{n}' for column in columns for n in FRAMES]
    keys = sorted(set.intersection(*(set(scores[a].rows) for a in arms)))
    design, outcome, groups = [], [], []
    for i, column in enumerate(columns):
        for n in FRAMES:
            for index, k in enumerate(keys):
                design.append([1, i, n == 8, n == 4, i * (n == 8), i * (n == 4)])
                outcome.append(scores[f'{column}_{n}'].rows[k]['strict_em'])
                groups.append(k[0] if cluster == 'scene' else index)
    model = sm.GEE(outcome, np.asarray(design, dtype=float), groups, family=sm.families.Binomial(),
                   cov_struct=sm.cov_struct.Exchangeable())
    fit = model.fit(cov_type='robust')
    beta, covariance = np.asarray(fit.params), np.asarray(fit.cov_params())
    if not fit.converged or not np.isfinite(beta).all() or not np.isfinite(covariance).all():
        raise RuntimeError(f'GEE did not converge for {columns} with {cluster} clusters')

    def contrast(weights):
        value = float(weights @ beta)
        se = float(np.sqrt(max(0., weights @ covariance @ weights)))
        return dict(odds_ratio=float(np.exp(value)), ci95=np.exp([value - norm.ppf(.975) * se,
                                                                 value + norm.ppf(.975) * se]).tolist(),
                    p=float(2 * norm.sf(abs(value / se))) if se else None)

    basis = np.eye(6)
    names = ('intercept', 'factor_at_32', 'frames_8_vs_32_at_factor_0', 'frames_4_vs_32_at_factor_0',
             'interaction_8_vs_32', 'interaction_4_vs_32')
    subcov = covariance[-2:, -2:]
    rank = np.linalg.matrix_rank(subcov)
    joint = float(chi2.sf(beta[-2:] @ np.linalg.pinv(subcov) @ beta[-2:], rank)) if rank else None
    return dict(n_questions=len(keys), n_rows=len(outcome), n_clusters=len(set(groups)), cluster=cluster,
                reference=columns[0], factor=columns[1], robust=True, correlation='exchangeable',
                working_correlation=float(fit.cov_struct.dep_params), joint_interaction_p=joint,
                coefficients={name: contrast(row) for name, row in zip(names, basis, strict=True)},
                factor_by_frames={str(n): contrast(basis[1] + (0 if n == 32 else basis[4 if n == 8 else 5]))
                                  for n in FRAMES})


def format_readme(results, usage, qa):
    def interval(row):
        delta = row['delta']['strict_em'] * 100
        lo, hi = (100 * p for p in row['delta_ci95']['strict_em'])
        return f'{delta:+.2f} pp [{lo:+.2f}, {hi:+.2f}]'

    labels = dict(markers_mean='编号（有 − 去除）', bev_mean='BEV（有 − 无）',
                  frames_4_vs_32_mean='4 帧 − 32 帧', markers_interaction_8_vs_32='编号 × 8 帧（对 32）',
                  markers_interaction_4_vs_32='编号 × 4 帧（对 32）', bev_interaction_8_vs_32='BEV × 8 帧（对 32）',
                  bev_interaction_4_vs_32='BEV × 4 帧（对 32）')
    lines = ['# factors_v1', '',
             'ScanQA 冻结测试集，500 题、47 场景。Qwen3-VL-Plus 共九个条件，其中两个沿用历史响应。', '',
             '| 严格 EM 效应 | 配对题数 | 差值 [95% CI] | Holm p |', '|---|---:|---:|---:|']
    for name, label in labels.items():
        row = results['contrasts'][name]
        adjusted = f"{row['holm_p']:.4g}" if 'holm_p' in row else '—'
        lines.append(f"| {label} | {row['n']} | {interval(row)} | {adjusted} |")
    lines += ['', '主效应在相应的帧数或输入列上等权平均。交互为相对 32 帧的效应差。区间来自 1,000 次逐题配对 bootstrap。', '']
    for name, label in (('markers', '编号'), ('bev', 'BEV')):
        question = results['gee'][name]['question']
        scene = results['gee'][name]['scene']
        qp, sp = (f'{value:.4g}' if value is not None else '不可估计'
                  for value in (question['joint_interaction_p'], scene['joint_interaction_p']))
        lines.append(f'- {label}交互的 GEE 联合检验 p 为 {qp}（按题聚类），{sp}（按场景聚类）。')
    lines += ['', f"本轮 3,500 个新格子有 {sum(results['conditions'][v]['n'] for v in factors.NEW):,} 个成功。"
              f"共发出 {usage['attempts_started']:,} 次请求，已知用量估价 ¥{usage['known_settled_cny']:.4f}，"
              f"另保留 ¥{usage['uncertain_reserve_cny']:.4f} 未知用量预留。实际扣费未知。", '',
              f"去编号后自动检测到 {qa['frames_with_residual']}/{qa['frames']} 帧残留。修复痕迹及历史对照的运行日期差异是本实验局限。", '',
              '逐帧数效应、官方次要指标、题型分组、输入 token、耗时及 GEE 优势比见 [完整评分](scores.json)。'
              ' 链路失败见 [排除清单](exclusions.json)。']
    return '\n'.join(lines) + '\n'


def score(digest):
    if ex.sha(SCORING_PLAN) != digest or any(ex.sha(p) != h for p, h in ex.read(SCORING_PLAN)['sources'].items()):
        raise ValueError('Frozen scoring sources changed')
    if (OUT / 'scores.json').exists() or (OUT / 'README.md').exists():
        raise FileExistsError('Scoring output already exists')
    records = terminal_responses()
    rows, excluded = load_rows(records)
    metrics.OUT = OUT
    modules = metrics.load_official_modules(metrics.ensure_dependencies())
    scores = {condition: ConditionScores(rows[condition], modules) for condition in factors.CONDITIONS}
    result = dict(conditions={}, contrasts={}, gee={},
                  analysis_plan_sha256=digest, bootstrap=dict(seed=0, n=1000, unit='question', cider_idf='recomputed'),
                  holm=dict(family=list(PRIMARY), test='question-block sign flip'))
    for condition, scored in scores.items():
        keys = tuple(sorted(scored.rows))
        types = {r['question_type'] for r in scored.rows.values()}
        result['conditions'][condition] = dict(scored.point(keys), by_type={
            t: scored.point(tuple(k for k in keys if scored.rows[k]['question_type'] == t)) for t in sorted(types)})
    for name, terms in contrasts().items():
        print(f'Scoring {name}', flush=True)
        result['contrasts'][name] = compare(terms, scores)
    adjusted = multipletests([result['contrasts'][name]['exact_p'] for name in PRIMARY], method='holm')[1]
    for name, pvalue in zip(PRIMARY, adjusted, strict=True):
        result['contrasts'][name]['holm_p'] = float(pvalue)
    for name, columns in (('markers', ('U_N', 'M_N')), ('bev', ('M_N', 'M_B'))):
        result['gee'][name] = {cluster: gee(scores, columns, cluster) for cluster in ('question', 'scene')}
    usage = ex.engine.status()
    qa = ex.read(OUT / 'marker_qa.json')['summary']
    readme = format_readme(result, usage, qa)
    ex.engine.write(OUT / 'scores.json', result)
    ex.engine.write(OUT / 'exclusions.json', excluded)
    ex.engine.write(OUT / 'actual_usage.json', usage)
    with (OUT / 'README.md').open('x', encoding='utf-8') as f:
        f.write(readme)
    print(readme, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'score'))
    parser.add_argument('--sha256')
    args = parser.parse_args()
    if args.action == 'freeze':
        print(freeze())
    else:
        score(args.sha256)
