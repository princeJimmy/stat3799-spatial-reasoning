"""Offline paired scoring for the registered sparse_v1 experiment.

Actual references are parsed only after both models' test ledgers and response
sets are terminal. Corpus CIDEr is recomputed within every paired resample.
"""
import argparse
from collections import Counter
from pathlib import Path

import numpy as np
from statsmodels.stats.multitest import multipletests

import analysis_v2_analysis as metrics
from factors_v1_analysis import ConditionScores
import factors_v1_experiment as qwen_inputs
import gpt4o_v1_inputs as gpt_inputs
import sparse_v1_runtime as runtime


ROOT, OUT = runtime.ROOT, runtime.OUT
REFERENCE = ROOT / 'results/baseline_v1/eval_set.json'
MODELS = ('gpt4o', 'qwen')
CONDITIONS = ('M_N_4', 'U_N_4', 'S5_4', 'Q5_4')
METRICS = ('strict_em', 'ROUGE_L', 'CIDEr')
HYPOTHESES = {'H1': ('U_N_4', 'S5_4'), 'H2': ('M_N_4', 'S5_4'),
              'H3': ('U_N_4', 'Q5_4'), 'H4': ('M_N_4', 'Q5_4')}


def save(name, value):
    runtime.publish(OUT / name, value)


def verify_frozen(path, expected_sha):
    if runtime.sha(path) != expected_sha:
        raise ValueError('Scoring manifest checksum changed')
    report = runtime.read(path)
    for name, digest in report['sources'].items():
        if runtime.sha(name) != digest:
            raise ValueError(f'Frozen sparse scoring source changed: {name}')
    return report


def freeze(gpt_plan, qwen_plan, render):
    sources = [Path(__file__).resolve(), ROOT / 'test_sparse_v1_analysis.py', ROOT / 'sparse_v1_runtime.py',
               ROOT / 'factors_v1_analysis.py', ROOT / 'analysis_v2_analysis.py', ROOT / 'run.py',
               ROOT / 'count_scoring_v2.py', ROOT / 'improve_v1_rules.py', REFERENCE,
               ROOT / 'results/factors_v1/scoring_manifest.json', qwen_inputs.plan_path(),
               qwen_inputs.plan_path().with_suffix('.sha256.json'), gpt_inputs.plan_path('4'),
               gpt_inputs.sidecar(gpt_inputs.plan_path('4')), OUT / 'ocr_qa.json', OUT / 'render_qa.md',
               Path(gpt_plan), Path(qwen_plan), Path(render)]
    for model, path in zip(MODELS, (gpt_plan, qwen_plan), strict=True):
        runtime.load_plan(path, model, 'test')
        sources.append(Path(path).with_suffix('.sha256.json'))
    sources.extend(ROOT / 'results/baseline_v1/deps/pycocoevalcap' / name for name in metrics.DEPENDENCY_FILES)
    sources.extend(metrics.UPSTREAM / name for name in ('eval.py', 'helper.py', 'box_utils.py'))
    for base, pattern in ((ROOT / 'results/gpt4o_v1/responses', '4_*.json'),
                          (ROOT / 'results/factors_v1/responses', 'test_*.json')):
        sources.extend(path for path in sorted(base.glob(pattern))
                       if '_M_N_4_' in path.name or '_U_N_4_' in path.name)
    data = dict(sources={str(p.resolve()): runtime.sha(p) for p in sources},
                plans=dict(gpt4o=str(Path(gpt_plan).resolve()), qwen=str(Path(qwen_plan).resolve())),
                render_manifest=str(Path(render).resolve()), bootstrap=dict(resamples=1000, seed=0, unit='question'),
                holm='four hypotheses separately within each model and metric; strict EM is primary',
                secondary_p='1000 within-question label swaps, seed 0, plus-one correction; full paired corpus IDF fixed under swaps')
    path = OUT / 'scoring_manifest.json'
    runtime.publish(path, data)
    return runtime.sha(path)


def terminal_records(plans):
    records, question_keys = {}, None
    for model in MODELS:
        plan = runtime.load_plan(plans[model], model, 'test')
        cells = plan['cells']
        root = OUT / 'runtime' / model
        starts = {f.name for f in (root / 'attempt_starts').glob('*.json')}
        attempts = {f.name for f in (root / 'attempts').glob('*.json')}
        if starts != attempts:
            raise ValueError(f'{model} has unresolved or unmatched dispatch records')
        paths = {p.stem: p for p in (root / 'responses').glob('*.json')}
        expected = {c['cell_id'] for c in cells}
        if not expected <= paths.keys():
            raise ValueError(f'{model} test is not complete; references remain unopened')
        keys = {metrics.row_key(c) for c in cells}
        if len(keys) != 500 or (question_keys is not None and keys != question_keys):
            raise ValueError('Sparse model test question sets differ')
        question_keys = keys
        records[model] = []
        for cell in cells:
            path = paths[cell['cell_id']]
            row = runtime.read(path)
            fields = ('cell_id', 'cell_sha256', 'stage', 'config', 'scene_id', 'qid')
            if any(row.get(k) != cell[k] for k in fields) or row.get('status') not in ('ok', 'transport_failure'):
                raise ValueError(f'Invalid terminal sparse response: {path.name}')
            if row['status'] == 'ok' and (not isinstance(row.get('answer'), str)
                                        or row.get('model') != runtime.MODEL_CONFIG[model]['generation']['model']):
                raise ValueError(f'Unexpected final answer or model: {path.name}')
            records[model].append((cell, row, path))
    return records, question_keys


def load_rows(records, identities, render_path):
    """This is the first function that parses the held-out reference file."""
    factors_manifest = runtime.read(ROOT / 'results/factors_v1/scoring_manifest.json')
    if runtime.sha(REFERENCE) != factors_manifest['sources'][str(REFERENCE)]:
        raise ValueError('Historical reference checksum differs')
    cases = metrics.unique_index(runtime.read(REFERENCE), 'frozen ScanQA references')
    if cases.keys() != identities:
        raise ValueError('Reference identities differ from the new test')
    render = runtime.read(render_path)
    questions = metrics.unique_index(render['questions'], 'rendered sparse questions')
    if questions.keys() != identities:
        raise ValueError('Rendered questions differ from the new test')
    raw = {model: {name: [] for name in CONDITIONS} for model in MODELS}
    exclusions = []

    def add(model, condition, cell, response, path):
        identity = metrics.row_key(cell)
        case, rendered = cases[identity], questions[identity]
        if qwen_inputs.baseline.prompt(case, 'P') != cell['prompt']:
            raise ValueError('Sparse or historical prompt differs from registered M_N_4')
        if response['status'] != 'ok':
            exclusions.append(dict(model=model, condition=condition, scene_id=identity[0], qid=identity[1],
                                   status=response['status'], response_file=str(path)))
            return
        row = metrics.analysis_row(case, response, path)
        row['latency_seconds'] = response.get('latency_seconds')
        if condition == 'U_N_4':
            row['mean_markers_per_frame'] = 0.
        else:
            counts = rendered[condition]['retained_counts']
            if len(counts) != 4 or any(type(n) is not int or n < 0 for n in counts):
                raise ValueError('Invalid renderer marker counts')
            row['mean_markers_per_frame'] = sum(counts) / 4
        row['q5_matched'] = bool(rendered['Q5_4']['matched'])
        raw[model][condition].append(row)

    for model in MODELS:
        for cell, row, path in records[model]:
            rendered = questions[metrics.row_key(cell)][cell['config']]
            if cell['images'] != rendered['images']:
                raise ValueError('New sparse response images differ from renderer manifest')
            add(model, cell['config'], cell, row, path)

    qwen_plan = qwen_inputs.validate()
    gpt_plan = gpt_inputs.load_plan('4')
    for model, plan, base in (('qwen', qwen_plan, ROOT / 'results/factors_v1'),
                              ('gpt4o', gpt_plan, ROOT / 'results/gpt4o_v1')):
        for condition in ('M_N_4', 'U_N_4'):
            cells = [c for c in plan['cells'] if c['config'] == condition]
            if {metrics.row_key(c) for c in cells} != identities or len(cells) != 500:
                raise ValueError(f'Historical {model}/{condition} coverage differs')
            for cell in cells:
                path = base / 'responses' / f"{cell['cell_id']}.json"
                row = runtime.read(path)
                if any(row.get(k) != cell[k] for k in ('cell_id', 'cell_sha256', 'config', 'scene_id', 'qid')):
                    raise ValueError(f'Historical response identity differs: {path.name}')
                if row.get('status') not in ('ok', 'transport_failure'):
                    raise ValueError('Historical control is not terminal')
                if condition == 'M_N_4' and cell['images'] != questions[metrics.row_key(cell)][condition]['images']:
                    raise ValueError('Historical dense frame order differs from renderer manifest')
                add(model, condition, cell, row, path)
    return raw, exclusions, render


def label_swap_p(differences):
    values = np.asarray(differences, dtype=float)
    if not values.size or not np.isfinite(values).all():
        raise ValueError('Label-swap test requires finite, nonempty paired effects')
    signs = np.random.default_rng(0).choice((-1, 1), size=(1000, len(values)))
    observed = abs(values.mean())
    null = abs((signs * values).mean(axis=1))
    return float((1 + np.count_nonzero(null >= observed - 1e-12)) / 1001)


def cider_contributions(scored, keys):
    """Swapping predictions keeps the paired reference corpus and its IDF fixed."""
    scorer = scored.cider_class(n=4)
    scorer.ctest, scorer.crefs = map(list, zip(*(scored.cooked[k] for k in keys), strict=True))
    mean, values = scorer.compute_score()
    if abs(mean - scored.point(keys)['metrics']['CIDEr']) > 1e-12:
        raise ValueError('CIDEr contribution mean differs from the corpus score')
    return np.asarray(values, dtype=float)


def compare(baseline, new, matched_only=False):
    keys = tuple(sorted(baseline.rows.keys() & new.rows.keys()))
    if matched_only:
        keys = tuple(k for k in keys if new.rows[k]['q5_matched'])
    if not keys:
        return dict(n=0, reason='No common successful questions in this registered subset')
    old_point, new_point = baseline.point(keys), new.point(keys)
    old_boot, new_boot = baseline.bootstrap(keys), new.bootstrap(keys)
    mcnemar = metrics.paired_binary([baseline.rows[k] for k in keys], [new.rows[k] for k in keys], 'strict_em')
    differences = {m: new_boot[m] - old_boot[m] for m in METRICS}
    rouge_difference = [new.rows[k]['ROUGE_L'] - baseline.rows[k]['ROUGE_L'] for k in keys]
    cider_difference = cider_contributions(new, keys) - cider_contributions(baseline, keys)
    pvalues = dict(strict_em=mcnemar['mcnemar_exact_two_sided_p'],
                   ROUGE_L=label_swap_p(rouge_difference), CIDEr=label_swap_p(cider_difference))
    return dict(n=len(keys), baseline=old_point, new=new_point,
                delta={m: new_point['metrics'][m] - old_point['metrics'][m] for m in METRICS},
                ci95={m: metrics.ci95(differences[m]) for m in METRICS}, mcnemar=mcnemar,
                p=pvalues, matched_subset=matched_only)


def annotate_holm(comparisons):
    for metric in METRICS:
        ordered = [comparisons[h].get('p', {}).get(metric, 1.) for h in HYPOTHESES]
        adjusted = multipletests(ordered, method='holm')[1]
        for name, value in zip(HYPOTHESES, adjusted, strict=True):
            if comparisons[name]['n']:
                comparisons[name].setdefault('holm_p', {})[metric] = float(value)


def describe(scored):
    keys = tuple(sorted(scored.rows))
    if not keys:
        return dict(n=0, metrics=None, average_markers_per_frame=None, usage=None)
    return dict(scored.point(keys), average_markers_per_frame=float(np.mean(
        [scored.rows[k]['mean_markers_per_frame'] for k in keys])))


def billing_and_fingerprints():
    costs = {}
    new_fingerprints = Counter()
    for model in MODELS:
        root = OUT / 'runtime' / model
        ledger = runtime.read(root / 'budget_ledger.json')
        adapter = runtime.api_adapter(model)
        attempts = [runtime.read(p) for p in (root / 'attempts').glob('*.json')]
        computed = sum(adapter.cost_nanos(a.get('usage')) or 0 for a in attempts) / runtime.NANO
        if abs(computed - ledger['spent']) > 1e-9 or ledger['inflight_reserve'] or ledger['queued_reserve']:
            raise ValueError('Final budget ledger does not match retained attempts')
        costs[model] = dict(ledger=ledger, attempts=len(attempts),
                            retries=sum(a['attempt'] > 1 for a in attempts))
        if model == 'gpt4o':
            new_fingerprints.update(a.get('system_fingerprint') for a in attempts if a.get('model'))
    return costs, {str(fp) if fp is not None else 'null': count for fp, count in new_fingerprints.items()}


def analyze(raw, modules):
    report = dict(models={}, bootstrap=dict(resamples=1000, seed=0, unit='question', corpus_cider='recomputed'),
                  primary_metric='strict_em', holm='each model × metric family has four preregistered hypotheses',
                  secondary_p='1000 within-question label swaps, seed0, plus-one correction; full paired corpus IDF fixed')
    for model in MODELS:
        scores = {c: ConditionScores(rows, modules) for c, rows in raw[model].items() if rows}
        conditions = {c: describe(scores[c]) if c in scores else dict(n=0, metrics=None) for c in CONDITIONS}
        comparisons = {}
        exploratory = {}
        for name, (old, new) in HYPOTHESES.items():
            print(f'Scoring {model}/{name}', flush=True)
            comparisons[name] = compare(scores[old], scores[new]) if old in scores and new in scores else dict(n=0)
            if new == 'Q5_4':
                exploratory[name] = compare(scores[old], scores[new], matched_only=True) if old in scores and new in scores else dict(n=0)
        annotate_holm(comparisons)
        report['models'][model] = dict(conditions=conditions, hypotheses=comparisons,
                                      exploratory_Q5_matched=exploratory)
    return report


def readme(report, costs, fingerprints, render, ocr_qa):
    lines = ['# sparse_v1', '',
             '| 模型 | 条件 | 成功题数 | 严格 EM | ROUGE-L | CIDEr | 平均编号/帧 | 平均输入 token |',
             '|---|---|---:|---:|---:|---:|---:|---:|']
    for model, detail in report['models'].items():
        for condition, row in detail['conditions'].items():
            if not row['n']:
                lines.append(f'| {model} | {condition} | 0 | — | — | — | — | — |')
                continue
            m, u = row['metrics'], row['usage']
            tokens = f"{u['average_input_tokens']:.1f}" if u['average_input_tokens'] is not None else '—'
            lines.append(f"| {model} | {condition} | {row['n']} | {100*m['strict_em']:.2f}% | "
                         f"{m['ROUGE_L']:.4f} | {m['CIDEr']:.4f} | {row['average_markers_per_frame']:.2f} | {tokens} |")
    lines += ['', '| 模型 | 假设（新条件 − 对照） | 配对题数 | 严格 EM Δpp [95% CI] / Holm p | ROUGE-L Δ [95% CI] / Holm p | CIDEr Δ [95% CI] / Holm p |',
              '|---|---|---:|---|---|---|']
    for model, detail in report['models'].items():
        for name, row in detail['hypotheses'].items():
            old, new = HYPOTHESES[name]
            values = []
            for metric in METRICS:
                if not row['n']:
                    values.append('—')
                    continue
                scale = 100 if metric == 'strict_em' else 1
                value = row['delta'][metric]*scale
                lo, hi = [x*scale for x in row['ci95'][metric]]
                values.append(f"{value:+.4f} [{lo:+.4f}, {hi:+.4f}] / {row['holm_p'][metric]:.4g}")
            lines.append(f"| {model} | {name} {new} − {old} | {row['n']} | " + ' | '.join(values) + ' |')
    lines += ['', 'GPT-4o 为主模型，千问为重复验证。严格 EM 使用精确 McNemar；ROUGE-L/CIDEr 的 p 使用 1,000 次逐题交换条件标签的随机化检验（种子 0，加一校正）。三个指标分别在各模型的四个假设内做 Holm 校正，严格 EM 是主指标。',
              '', 'Q5 有匹配题目的探索性子集结果见 scores.json。配对比较分别使用涉及条件的共同成功题，保留空答案并排除链路失败。', '',
              '## 离线质控与费用', '',
              f"OCR 助手非盲目视核对 {ocr_qa['manual_sample_n']} 个单圆点，正确 {ocr_qa['manual_correct']} 个"
              f"（{ocr_qa['manual_accuracy']:.2%}）；未知 {ocr_qa['unknown']}/{ocr_qa['circles']}"
              f"（{ocr_qa['unknown_single_rate']:.2%}）。重叠簇 {ocr_qa['clusters']} 个单列移除。"
              '平均编号数按单圆点统计，U 条件为零个主动保留编号。见 [ocr_qa.md](ocr_qa.md)。',
              f"Q5 无匹配 {render['summary']['q5_without_match']}/{render['summary']['question_count']} 题"
              f"（{render['summary']['q5_without_match_fraction']:.2%}）。图像密度和8张随机图对照见 [render_qa.md](render_qa.md)。"]
    for model, data in costs.items():
        ledger = data['ledger']
        lines.append(f"- {model} 共 {data['attempts']} 次尝试（重试 {data['retries']} 次），已知用量估价 "
                     f"{ledger['currency']} {ledger['spent']:.6f}，未知用量预留 {ledger['unknown_reserve']:.6f}。")
    fp = ', '.join(f'{name} ({count})' for name, count in fingerprints.items()) or '无可用值'
    old_fp = ', '.join(f'{name} ({count})' for name, count in report['historical_gpt4o_fingerprints'].items()) or '无可用值'
    lines += ['', f'本轮 GPT-4o 返回的 system_fingerprint 及次数为 {fp}。历史 4 帧对照为 {old_fp}。'
              '历史对照来自更早的运行，服务端配置变化可能影响跨运行比较。', '',
              '完整配对结果见 [scores.json](scores.json)，排除记录见 [exclusions.json](exclusions.json)。']
    return '\n'.join(lines) + '\n'


def score(manifest, digest):
    config = verify_frozen(manifest, digest)
    if (OUT / 'scores.json').exists() or (OUT / 'README.md').exists():
        raise FileExistsError('Scoring artifacts already exist')
    records, keys = terminal_records(config['plans'])
    raw, exclusions, render = load_rows(records, keys, config['render_manifest'])
    previous = metrics.OUT
    metrics.OUT = OUT
    try:
        modules = metrics.load_official_modules(metrics.ensure_dependencies())
        report = analyze(raw, modules)
    finally:
        metrics.OUT = previous
    costs, fingerprints = billing_and_fingerprints()
    historical = Counter()
    for path in (ROOT / 'results/gpt4o_v1/responses').glob('4_*.json'):
        row = runtime.read(path)
        if row['config'] in ('M_N_4', 'U_N_4'):
            historical[str(row.get('system_fingerprint'))] += 1
    report.update(billing=costs, system_fingerprints=fingerprints,
                  historical_gpt4o_fingerprints=dict(historical),
                  scoring_manifest_sha256=digest)
    text = readme(report, costs, fingerprints, render, runtime.read(OUT / 'ocr_qa.json'))
    save('scores.json', report)
    save('exclusions.json', exclusions)
    with (OUT / 'README.md').open('x', encoding='utf-8') as stream:
        stream.write(text)
    print(text, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'score'))
    parser.add_argument('--gpt4o-plan', type=Path)
    parser.add_argument('--qwen-plan', type=Path)
    parser.add_argument('--render-manifest', type=Path)
    parser.add_argument('--manifest', type=Path, default=OUT / 'scoring_manifest.json')
    parser.add_argument('--sha256')
    args = parser.parse_args()
    if args.action == 'freeze':
        print(freeze(args.gpt4o_plan, args.qwen_plan, args.render_manifest))
    else:
        score(args.manifest, args.sha256)
