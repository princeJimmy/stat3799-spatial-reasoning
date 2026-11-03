#!/usr/bin/env python3
"""Offline preregistered object-list selection and paired evaluation.

Reference files are opened only after every cell of the relevant phase has a
terminal record. Official metrics/bootstrap reuse analysis_v2's isolated adapter
of baseline_v1_score; no old source/result is written and no API is called.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np

sys.dont_write_bytecode = True
from improve_v1_rules import classify, postprocess
from count_scoring_v2 import score_count

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/objlist_v1'
DEV = ROOT / 'results/improve_v1'
BASE = ROOT / 'results/baseline_v1/resume_20261102_01/final'
VARIANTS = ('L1', 'L2', 'L3', 'L4')
EXPECTED = {'dev': 200, 'test': 500}
_spec = importlib.util.spec_from_file_location('_objlist_offline_metrics', ROOT / 'analysis_v2_analysis.py')
metrics = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(metrics)
metrics.OUT = OUT
metrics.STATS = OUT / 'statistics'
read, sha, key = metrics.read, metrics.sha, metrics.row_key


def save(name, value):
    path = OUT / name
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n') if not isinstance(value, str) else value
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError('Analysis output must remain in objlist_v1')
    if path.exists() and path.read_text() != data:
        raise RuntimeError(f'Refuse to overwrite an existing analysis artifact: {name}')
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(data, encoding='utf-8')


def terminal_phase(stage):
    """Verify frozen sources and all terminal records BEFORE accessing references."""
    path = OUT / f'{stage}_request_plan.json'
    if sha(path) != read(path.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Frozen request plan checksum mismatch')
    plan = read(path)
    if plan['phase'] != stage or plan['seed'] != 0:
        raise ValueError('Frozen phase/seed mismatch')
    for source, expected in plan['source_sha256'].items():
        if sha(source) != expected:
            raise ValueError(f'frozen_source_code_changed: {source}')
    wanted = list(VARIANTS) if stage == 'dev' else ([plan['selected']] if plan['selected'] == 'L3' else [plan['selected'], 'L3'])
    if plan['variants'] != wanted:
        raise ValueError('Registered phase conditions mismatch')
    if len(plan['cells']) != EXPECTED[stage] * len(wanted):
        raise ValueError('Registered phase size mismatch')
    responses, identity = {}, set()
    for cell in plan['cells']:
        unsigned = {k: v for k, v in cell.items() if k != 'cell_sha256'}
        canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
        if hashlib.sha256(canonical).hexdigest() != cell['cell_sha256']:
            raise ValueError('Frozen cell checksum mismatch')
        p = OUT / 'responses' / (cell['cell_id'] + '.json')
        if not p.exists():
            raise RuntimeError(f'Phase is not terminal; references remain unopened: {cell["cell_id"]}')
        response = read(p)
        if (response.get('cell_sha256') != cell['cell_sha256'] or key(response) != key(cell)
                or response.get('stage') != stage or response.get('config') != cell['config']
                or response.get('cell_id') != cell['cell_id']):
            raise ValueError(f'Response identity mismatch: {p.name}')
        if response.get('status') not in ('ok', 'transport_failure'):
            raise RuntimeError(f'Nonterminal/unknown response status: {p.name}')
        if response['status'] == 'ok' and not isinstance(response.get('answer'), str):
            raise ValueError(f'Successful response has no string final answer: {p.name}')
        pair = (cell['config'], key(cell))
        if pair in identity:
            raise ValueError('Duplicate phase question/configuration')
        identity.add(pair)
        responses[cell['cell_id']] = response
    per_variant = [{key(c) for c in plan['cells'] if c['config'] == v} for v in wanted]
    if any(len(s) != EXPECTED[stage] for s in per_variant) or any(s != per_variant[0] for s in per_variant):
        raise ValueError('Conditions must share the registered question set')
    return plan, responses


def reference_cases(stage, plan):
    source = DEV / 'dev_set.json' if stage == 'dev' else BASE / 'eval_set.json'
    frozen = plan['source_sha256'].get(str(source.resolve()))
    if frozen is None or sha(source) != frozen:
        raise ValueError('Reference split not frozen or changed')
    cases = metrics.unique_index(read(source), 'frozen reference cases')
    if set(cases) != {key(c) for c in plan['cells']} or len(cases) != EXPECTED[stage]:
        raise ValueError('Reference and request identities differ')
    for cell in plan['cells']:
        if cases[key(cell)]['prompt'] != cell['question']:
            raise ValueError('Frozen question and reference question differ')
    return cases


def make_row(case, response, source, processed=False):
    row = metrics.analysis_row(case, response, source)
    row['model_full_output'] = row['answer']
    row['postprocessed'] = processed
    if processed:
        row['answer'] = postprocess(row['answer'], row['question_type'])
    return row


def phase_rows(stage):
    plan, responses = terminal_phase(stage)
    cases = reference_cases(stage, plan)
    rows = {v: [] for v in plan['variants']}
    exclusions = []
    for cell in plan['cells']:
        response = responses[cell['cell_id']]
        source = OUT / 'responses' / (cell['cell_id'] + '.json')
        if response['status'] == 'ok':
            rows[cell['config']].append(make_row(cases[key(cell)], response, source, cell['config'] == 'L4'))
        else:
            exclusions.append(dict(config=cell['config'], scene_id=cell['scene_id'], qid=cell['qid'],
                                   status=response['status'], source_response=str(source)))
    for name in rows:
        rows[name].sort(key=key)
    return plan, cases, rows, exclusions


def cached_rows(stage, label, cases):
    rows, excluded = [], []
    if stage == 'test' and label == 'P':
        path = BASE / 'scores_P.json'
        records = metrics.unique_index(read(path)['rows'], 'completed baseline P')
    else:
        records = None
    if stage == 'test' and label == 'S2_post' and read(DEV / 'final_selected.json')['name'] != 'S2_post':
        raise ValueError('Historical final configuration is not the registered S2_post')
    for identity, case in sorted(cases.items()):
        if records is not None:
            response = records.get(identity)
            if response is not None:
                response = dict(response, status='ok')
        else:
            source_name = 'final' if stage == 'test' else ('S2' if label in ('S2', 'S2_post') else 'P0')
            path = DEV / 'responses' / f"{stage}_{source_name}_{case['scene_id']}_{case['qid']}.json"
            response = read(path) if path.exists() else None
        if response is not None and response.get('status') == 'ok' and isinstance(response.get('answer'), str):
            rows.append(make_row(case, response, path, label == 'S2_post'))
        else:
            excluded.append(dict(config=label, scene_id=identity[0], qid=identity[1],
                                 status=response.get('status', 'missing_status') if response else 'missing_cached_response',
                                 source_response=str(path)))
    return rows, excluded


def binary(rows, scorer):
    result = metrics.score_binary(rows, scorer.clean_answer, scorer.answer_match)
    for row in result:
        if row['question_type'] == '计数':
            row['count_v2'] = score_count(row['answer'], row['ref_captions'])
    return result


def summary(rows, scorer):
    if not rows:
        raise ValueError('No successful rows available for scoring')
    point = scorer.point(rows)
    count = [r for r in rows if r['question_type'] == '计数']
    if count:
        point['count_v2'] = sum(r['count_v2']['correct'] for r in count) / len(count)
    return dict(n=len(rows), metrics=point, usage=metrics.usage_summary(rows), count_n=len(count))


def summarize_types(rows, scorer):
    return {t: summary([r for r in rows if r['question_type'] == t], scorer)
            for t in sorted({r['question_type'] for r in rows})}


def choose(rows):
    """Exactly the four registered criteria; unresolved complete ties stop."""
    if set(rows) != set(VARIANTS):
        raise ValueError('Selection requires exactly L1,L2,L3,L4')
    indices = {v: metrics.unique_index(rows[v], v) for v in VARIANTS}
    common = sorted(set.intersection(*(set(index) for index in indices.values())))
    if not common:
        raise ValueError('No common successful development questions')
    selection_rows = {v: [indices[v][k] for k in common] for v in VARIANTS}
    criteria = {}
    for variant, rr in selection_rows.items():
        inputs = [(r.get('usage') or {}).get('prompt_tokens') for r in rr]
        if any(not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in inputs):
            raise ValueError('Selection requires actual input token usage for every common row')
        criteria[variant] = dict(n=len(rr), strict_em=sum(r['strict_em'] for r in rr) / len(rr),
            refined_em=sum(r['EM1_refined'] for r in rr) / len(rr),
            official_em=sum(r['EM1'] for r in rr) / len(rr), average_input_tokens=sum(inputs) / len(inputs))
    def rank(v):
        c = criteria[v]
        return c['strict_em'], c['refined_em'], c['official_em'], -c['average_input_tokens']
    best = max(rank(v) for v in VARIANTS)
    winners = [v for v in VARIANTS if rank(v) == best]
    if len(winners) != 1:
        raise RuntimeError('Unresolved complete preregistered selection tie: ' + ', '.join(winners))
    return dict(selected=winners[0], selection_common_n=len(common), common_questions=[list(k) for k in common],
                criteria=criteria, rule=['strict_em', 'refined_em', 'official_em', 'fewer_actual_input_tokens'],
                test_outcomes_used=False)


def compare(old, new, scorer, name, bootstrap=False):
    old, new = metrics.align_rows(old, new)
    metrics.assert_paired(old, new)
    a, z = summary(old, scorer), summary(new, scorer)
    result = dict(comparison=name, common_successful_n=len(old), baseline=a, new=z,
        delta={m: z['metrics'][m] - a['metrics'][m] for m in a['metrics']},
        paired_tests={m: metrics.paired_binary(old, new, m) for m in metrics.BINARY_METRICS},
        by_type={})
    for t in sorted({r['question_type'] for r in old}):
        aa = [r for r in old if r['question_type'] == t]
        zz = [r for r in new if r['question_type'] == t]
        at, zt = summary(aa, scorer), summary(zz, scorer)
        result['by_type'][t] = dict(n=len(aa), baseline=at, new=zt,
            delta={m: zt['metrics'][m] - at['metrics'][m] for m in at['metrics']},
            paired_tests={m: metrics.paired_binary(aa, zz, m) for m in metrics.BINARY_METRICS})
    if bootstrap:
        idx = metrics.resample_indices(len(old))
        a_samples = scorer.bootstrap(old, a['metrics'], idx, name + ' baseline')
        z_samples = scorer.bootstrap(new, z['metrics'], idx, name + ' new')
        counts_a = [r for r in old if r['question_type'] == '计数']
        counts_z = [r for r in new if r['question_type'] == '计数']
        if counts_a:
            count_idx = metrics.resample_indices(len(counts_a))
            for rr, samples in ((counts_a, a_samples), (counts_z, z_samples)):
                values = np.array([r['count_v2']['correct'] for r in rr], dtype=float)
                samples['count_v2'] = values[count_idx].mean(axis=1).tolist()
        result['ci95'] = {m: dict(baseline=metrics.ci95(a_samples[m]), new=metrics.ci95(z_samples[m]),
            delta=metrics.ci95(np.asarray(z_samples[m]) - np.asarray(a_samples[m]))) for m in a_samples}
        result['bootstrap'] = dict(seed=0, resamples=1000, unit='question', paired=True,
            scene_cluster=False, cider_idf='recomputed per resampled corpus', count_v2='count-only subset, seed0,1000resamples')
        save(f'statistics/bootstrap_{name}.json', dict(row_order=[list(key(r)) for r in old],
            indices_sha256=hashlib.sha256(idx.astype('<i8').tobytes()).hexdigest(),
            seed=0, resamples=1000, baseline_samples=a_samples, new_samples=z_samples))
    save(f'statistics/paired_{name}.json', result)
    save(f'statistics/scored_{name}.json', dict(baseline_rows=old, new_rows=new))
    return result


def metric_table(items):
    head = '|条件|n|严格EM|refined EM|官方EM@1|同清洗EM@1|ROUGE-L×100|CIDEr×100|平均输入token|\n|---|---:|---:|---:|---:|---:|---:|---:|---:|\n'
    for label, item in items:
        m = item['metrics']
        token = item['usage']['average_input_tokens']
        head += f"|{label}|{item['n']}|{m['strict_em']:.2%}|{m['EM1_refined']:.2%}|{m['EM1']:.2%}|{m['EM1_corrected']:.2%}|{m['ROUGE_L']*100:.2f}|{m['CIDEr']*100:.2f}|{token:.2f}|\n"
    return head


def select(scorer):
    if (OUT / 'test_request_plan.json').exists():
        raise RuntimeError('Test already frozen; development selection cannot be rerun')
    plan, cases, raw, exclusions = phase_rows('dev')
    scored = {v: binary(rr, scorer) for v, rr in raw.items()}
    decision = choose(scored)
    controls = {}
    for label in ('P0', 'S2', 'S2_post'):
        rr, failed = cached_rows('dev', label, cases)
        controls[label] = binary(rr, scorer)
        exclusions.extend(failed)
    allrows = {**scored, **controls}
    summaries = {v: dict(**summary(rr, scorer), by_type=summarize_types(rr, scorer)) for v, rr in allrows.items()}
    comparisons = {v: compare(controls['P0'], scored[v], scorer, 'dev_' + v + '_vs_P0') for v in VARIANTS}
    common = {tuple(k) for k in decision['common_questions']}
    common_summary = {v: summary([r for r in rr if key(r) in common], scorer) for v, rr in scored.items()}
    decision.update(request_plan_sha256=sha(OUT / 'dev_request_plan.json'),
                    preregistration_sha256=plan['prereg_sha256'],
                    reference_set_sha256=sha(DEV / 'dev_set.json'))
    save('dev_results.json', dict(all_successful=summaries, common_selection=common_summary,
        selection=decision, paired_to_P0=comparisons, planned_per_condition=EXPECTED['dev'], exclusions=exclusions))
    save('dev_scored_rows.json', allrows)
    save('dev_exclusions.json', exclusions)
    text = '# objlist_v1 开发集选择\n\n'
    text += '四条件全部终结后离线评分；仅开发集参与选择。L1–L3评原始输出，L4评既有S1后处理结果。P0、S2、S2_post均复用旧响应，未新增调用。\n\n'
    text += '各条件全部成功返回题目（链路失败排除并单列）：\n\n' + metric_table(summaries.items())
    text += f"\n选择只用四条件共同成功的 {decision['selection_common_n']} 题，按严格EM、refined EM、官方EM@1、实际平均输入token较少者逐项排序。selected={decision['selected']}。\n\n"
    text += metric_table(common_summary.items())
    text += '\n相对P0的各自共同成功配对差：\n\n|条件|配对n|严格EM差pp|McNemar双侧p|\n|---|---:|---:|---:|\n'
    for v, r in comparisons.items():
        text += f"|{v}|{r['common_successful_n']}|{r['delta']['strict_em']*100:.2f}|{r['paired_tests']['strict_em']['mcnemar_exact_two_sided_p']:.6g}|\n"
    text += '\n按 improve_v1 新题型分列（各条件成功题目）：\n\n'
    text += metric_table((v + '/' + t, typed) for v, s in summaries.items() for t, typed in s['by_type'].items())
    text += '\nBLEU、METEOR等全部官方指标及逐题评分保存在dev_results.json、statistics/。失败不计模型答错；UNKNOWN/成功空答案仍计错。没有额外调参。\n\n'
    exception = read(OUT / 'execution_provenance.json')['source_hash_exception']
    declared_source_hash = read(OUT / 'object_lists.json')['source_sha256']
    if not exception.get('equality_assertion_passed') or exception['source_sha256'] != declared_source_hash:
        raise ValueError('Source byte-hash test provenance does not match the declared list source')
    text += ('测试例外记录见execution_provenance.json：经用户允许，原test_objlist_v1中的'
             'test_covers_all_dev_and_test_scenes仅对源.pt读取字节计算SHA256，与object_lists.json.source_sha256比对；未解析Mask3D内容。'
             f'SHA256={declared_source_hash}；一致断言通过。'
             '本分析只读取已冻结清单来源声明，不读取该.pt。\n')
    save('dev_log.md', text)
    save('dev_selection.json', decision)
    return decision


def h1(delta, p):
    if delta > 0 and p < .05:
        return '支持'
    if delta > 0:
        return '方向一致、未达显著'
    return '不支持'


def actual_usage():
    attempts = [read(p) for p in sorted((OUT / 'attempts').glob('*.json'))]
    starts = list((OUT / 'attempt_starts').glob('*.json'))
    if len(starts) != len(attempts):
        raise RuntimeError('Cannot finalize usage with unresolved request starts')
    by = {}
    for a in attempts:
        label = a['stage'] + '/' + a['config']
        c = by.setdefault(label, dict(attempts=0, retries=0, prompt_tokens=0, completion_tokens=0,
            total_tokens=0, known_cost_microcny=0, unknown_reserve_microcny=0, missing_usage=0,
            statuses={}, latency_seconds=0.))
        c['attempts'] += 1
        c['retries'] += int(a['attempt'] > 1)
        c['known_cost_microcny'] += a['settled_known_microcny']
        c['unknown_reserve_microcny'] += a['uncertain_reserve_microcny']
        c['statuses'][a['status']] = c['statuses'].get(a['status'], 0) + 1
        c['latency_seconds'] += a.get('latency_seconds', 0.)
        usage = a.get('usage') or {}
        c['missing_usage'] += int(not usage)
        for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
            c[field] += usage.get(field, 0)
    fields = ('attempts', 'retries', 'prompt_tokens', 'completion_tokens', 'total_tokens',
              'known_cost_microcny', 'unknown_reserve_microcny', 'missing_usage', 'latency_seconds')
    total = {field: sum(c[field] for c in by.values()) for field in fields}
    total.update(known_nominal_cost_cny=total['known_cost_microcny'] / 1e6,
        unknown_reserve_cny=total['unknown_reserve_microcny'] / 1e6,
        budget_exposure_cny=(total['known_cost_microcny'] + total['unknown_reserve_microcny']) / 1e6,
        actual_bill='unknown', by_configuration=by)
    save('actual_usage.json', total)
    return total


def test_analysis(scorer):
    plan, cases, raw, exclusions = phase_rows('test')
    decision = read(OUT / 'dev_selection.json')
    if plan['selected'] != decision['selected']:
        raise ValueError('Test selected differs from frozen development decision')
    selected = decision['selected']
    scored = {v: binary(rr, scorer) for v, rr in raw.items()}
    controls = {}
    for label in ('P', 'S2_post'):
        rr, failed = cached_rows('test', label, cases)
        controls[label] = binary(rr, scorer)
        exclusions.extend(failed)
    results = {}
    pairs = [('selected_vs_P', 'P', selected), ('selected_vs_S2_post', 'S2_post', selected)]
    if selected != 'L3':
        pairs.append(('L3_vs_P', 'P', 'L3'))
    for name, baseline, variant in pairs:
        results[name] = compare(controls[baseline], scored[variant], scorer, name, bootstrap=True)
    if selected == 'L3':
        results['L3_vs_P'] = results['selected_vs_P']
    primary = results['selected_vs_P']
    decision_h1 = dict(selected=selected, delta=primary['delta']['strict_em'],
        exact_two_sided_p=primary['paired_tests']['strict_em']['mcnemar_exact_two_sided_p'])
    decision_h1['verdict'] = h1(decision_h1['delta'], decision_h1['exact_two_sided_p'])
    decision_h1['rule'] = 'delta >0 and exact two-sided McNemar p <0.05; positive nonsignificant=direction only; otherwise unsupported'
    save('test_results.json', dict(selected=selected, H1=decision_h1, comparisons=results,
        planned_per_condition=EXPECTED['test'], exclusions=exclusions, metric_notes=metrics.METRIC_NOTES,
        count_v2_note='Unmodified count_scoring_v2 on counting questions only. Pre-registration excludes linkage failures; within successful paired counting rows unparseable/conflicting references and invalid numeric answers remain in denominator.'))
    save('test_exclusions.json', exclusions)
    cost = actual_usage()
    dev = read(OUT / 'dev_results.json')
    text = '# objlist_v1 结果\n\n'
    text += f"开发集200题、23场景；四条件共同成功{decision['selection_common_n']}题用于选择。L4含S2提示和S1后处理；其余评原输出。\n\n"
    text += metric_table((v, dev['common_selection'][v]) for v in VARIANTS)
    text += f"\n按预注册四级排序选择 **{selected}**；测试结果未参与选择，无额外调参。\n\n"
    text += f"测试集冻结500题、47场景；主比较共同成功n={primary['common_successful_n']}。\n\n"
    text += metric_table([('P', primary['baseline']), (selected, primary['new'])])
    lo, hi = primary['ci95']['strict_em']['delta']
    text += f"\n严格EM差{decision_h1['delta']*100:+.2f}pp（95%配对CI [{lo*100:.2f}, {hi*100:.2f}]），精确双侧McNemar p={decision_h1['exact_two_sided_p']:.6g}；**H1：{decision_h1['verdict']}**。"
    secondary = results['selected_vs_S2_post']
    text += f"相对S2_post，n={secondary['common_successful_n']}，严格EM差{secondary['delta']['strict_em']*100:+.2f}pp。\n\n"
    efficiency = results['L3_vs_P']
    ai = efficiency['baseline']['usage']['average_input_tokens']; zi = efficiency['new']['usage']['average_input_tokens']
    efficiency_note = 'L3本身即开发集选出的selected，同一次测试兼报效率。' if selected == 'L3' else 'L3为预注册次要分析，未用于替换selected。'
    text += f"L3效率比较n={efficiency['common_successful_n']}：相对P严格EM差{efficiency['delta']['strict_em']*100:+.2f}pp；平均输入token {ai:.2f}→{zi:.2f}（{(zi/ai-1)*100:+.2f}%）。{efficiency_note}\n\n"
    text += f"新增请求{cost['attempts']}次（重试{cost['retries']}次），已知输入/输出token {cost['prompt_tokens']:,}/{cost['completion_tokens']:,}。已知usage标价估算¥{cost['known_nominal_cost_cny']:.6f}；未知用量预留¥{cost['unknown_reserve_cny']:.6f}，预算占用¥{cost['budget_exposure_cny']:.6f}；实际扣费未知。\n\n"
    text += (f"开发新终态失败{len([r for r in dev['exclusions'] if r['config'] in VARIANTS])}条，测试新终态失败{len([r for r in exclusions if r['config'] in VARIANTS])}条；链路失败按题排除，其他答错保留。"
             '全部官方指标、同清洗EM@1、分题型与count_v2见dev_results.json/test_results.json/statistics/。1000次题级配对bootstrap，种子0；CIDEr逐次重算IDF，非场景聚类区间。\n')
    save('README.md', text)
    return dict(selected=selected, H1=decision_h1, cost=cost)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('select', 'test'))
    args = parser.parse_args()
    # Gate before scorer initialization (also before any reference access).
    terminal_phase('dev' if args.command == 'select' else 'test')
    with metrics.OfficialScorer() as scorer:
        result = select(scorer) if args.command == 'select' else test_analysis(scorer)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
