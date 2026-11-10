"""Frozen development-only fusion analysis. No API, credentials, or held-out data.

Run with the repository's scientific Python environment, using -B:
    python -B offline_fusion_v1.py freeze
    python -B offline_fusion_v1.py build
    python -B offline_fusion_v1.py analyze
    python -B offline_fusion_v1.py validate

Existing artifacts are immutable. The PLAN is frozen before this implementation;
the implementation and input bytes are frozen before model/reference parsing.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import traceback

import metric_tool_check_v1 as base
import metric_tool_check_v2 as frozen_tool
import vsi_v1_scoring as scoring

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/offline_fusion_v1'
TOOL_DIR = ROOT / 'results/metric_tool_check_v2'
SELECTION = ROOT / 'results/vsi_v2/selection.json'
QUESTIONS = ROOT / 'results/vsi_v2/local_data/questions.json'
REFERENCES = ROOT / 'results/vsi_v2/local_data/test_pruned.parquet'
MODEL_ANSWERS = ROOT / 'results/vsi_objlist_v1/paired_scores.json'
TASKS = base.TASKS
MODELS = ('q36_R_G32', 'q3_R_G32')
COUNTS = dict(zip(TASKS, (83, 108, 14)))
METHODS = ('A', 'B1', 'B2', 'C1', 'C2', 'C3')
OLD_CODE = ('metric_tool_check_v2.py', 'metric_tool_check_v1.py',
            'spatial_scoring.py', 'run.py', 'vsi_v1_scoring.py')
INPUTS = [ROOT / name for name in OLD_CODE] + [
    ROOT / 'offline_fusion_v1.py', ROOT / 'test_offline_fusion_v1.py',
    SELECTION, QUESTIONS, REFERENCES, MODEL_ANSWERS,
    TOOL_DIR / 'freeze.json', TOOL_DIR / 'freeze.sha256',
    TOOL_DIR / 'PLAN.md', TOOL_DIR / 'PLAN.sha256',
    TOOL_DIR / 'tool_answers.json', TOOL_DIR / 'tool_answers.sha256',
    OUT / 'PLAN.md', OUT / 'PLAN.sha256', OUT / 'PLAN_FREEZE.json',
    OUT / 'DEV_SET_DECLARATION.md',
]
read, sha, write_new, now = base.read, base.sha, base.write_new, base.now


def event(action, **fields):
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    write_new(OUT / 'events' / f'{stamp}_{action}.json',
              dict(at=now(), action=action, **fields))


class AccessGuard:
    """Audit Python file opens and block network/subprocess activity in CLI runs.

    Parquet receives an explicitly opened file handle, so its path is audited
    before the Arrow native reader is called. No dataset discovery is used.
    """
    def __init__(self):
        self.reads = Counter()
        self.denied = []
        self.active = True
        self.allowed = {p.resolve() for p in INPUTS}

    def __call__(self, name, args):
        if not self.active:
            return
        if name in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
            self.denied.append(dict(event=name, reason='offline_only'))
            raise RuntimeError('offline_only: network/subprocess access forbidden')
        if name != 'open' or isinstance(args[0], int):
            return
        path = Path(os.fsdecode(args[0])).resolve()
        mode = args[1] or ''
        flags = args[2] or 0
        writing = any(c in mode for c in 'wax+') or bool(flags & (os.O_WRONLY | os.O_RDWR))
        protected = any(path.is_relative_to(ROOT / 'results' / d) for d in
                        ('vsi_v1', 'vsi_metric_confirm_v1', 'vsi_metric_confirm_v2'))
        reason = None
        if path.name.startswith('.env') or protected:
            reason = 'protected_or_credentials'
        elif writing and not path.is_relative_to(OUT):
            reason = 'write_outside_new_results'
        elif path.is_relative_to(ROOT / 'results') and not path.is_relative_to(OUT):
            library = path.is_relative_to(ROOT / 'results/gpt4o_v1/deps/venv')
            if path not in self.allowed and not library:
                reason = 'data_outside_explicit_allowlist'
        if reason:
            self.denied.append(dict(path=str(path), reason=reason))
            raise RuntimeError(f'{reason}: {path}')
        if not writing and path.is_relative_to(ROOT) and not path.is_relative_to(ROOT / 'results/gpt4o_v1/deps/venv'):
            self.reads[str(path.relative_to(ROOT))] += 1

    def summary(self):
        return dict(audit_at=now(), allowed_scope='vsi_v2 test IDs only (development, 570)',
                    project_file_reads=dict(sorted(self.reads.items())), denied=self.denied,
                    model_api_calls=0, cost_cny=0,
                    enforcement='Python open audit + explicit parquet handle + socket/subprocess blockade')


def check_hash_sidecar(path, sidecar):
    if sha(path) != Path(sidecar).read_text().split()[0]:
        raise ValueError(f'hash_mismatch: {path}')


def check_original_method():
    check_hash_sidecar(TOOL_DIR / 'freeze.json', TOOL_DIR / 'freeze.sha256')
    previous = read(TOOL_DIR / 'freeze.json')
    checked = []
    for path in [ROOT / name for name in OLD_CODE] + [SELECTION, QUESTIONS, REFERENCES, MODEL_ANSWERS, TOOL_DIR / 'PLAN.md']:
        # Deliberately NOT iterating previous.sources: it lists protected files.
        expected = previous['sources'][str(path)]
        if sha(path) != expected:
            raise ValueError(f'frozen_tool_or_development_input_changed: {path}')
        checked.append(str(path.relative_to(ROOT)))
    if frozen_tool.SYNONYMS != previous['settings']['synonyms']:
        raise ValueError('frozen_synonyms_changed')
    check_hash_sidecar(TOOL_DIR / 'tool_answers.json', TOOL_DIR / 'tool_answers.sha256')
    return checked


def freeze():
    if (OUT / 'freeze.json').exists():
        return verify()
    if any((OUT / name).exists() for name in ('predictions.json', 'scores.json')):
        raise ValueError('freeze_after_analysis_forbidden')
    check_hash_sidecar(OUT / 'PLAN.md', OUT / 'PLAN.sha256')
    stamp = read(OUT / 'PLAN_FREEZE.json')
    if stamp['sha256'] != sha(OUT / 'PLAN.md') or any(stamp[k] for k in
            ('model_answers_parsed', 'reference_values_read', 'scores_computed', 'model_api_calls')):
        raise ValueError('invalid_plan_freeze')
    checked = check_original_method()
    data = dict(at=now(), sources={str(p.relative_to(ROOT)): sha(p) for p in INPUTS},
                original_method_verified=checked,
                settings=dict(seed=0, bootstrap_reps=1000, gain_threshold=.03,
                              ci_lower_strictly_positive=True, methods=METHODS,
                              models=MODELS, numeric_task_counts=COUNTS,
                              official_commit=scoring.OFFICIAL_COMMIT),
                model_answers_parsed=False, reference_values_read=False,
                scores_computed=False, model_api_calls=0, cost_cny=0)
    write_new(OUT / 'freeze.json', data)
    write_new(OUT / 'freeze.sha256', sha(OUT / 'freeze.json') + '  freeze.json\n')
    event('freeze', freeze_sha256=sha(OUT / 'freeze.json'))
    return data


def verify():
    check_hash_sidecar(OUT / 'freeze.json', OUT / 'freeze.sha256')
    manifest = read(OUT / 'freeze.json')
    for name, expected in manifest['sources'].items():
        if sha(ROOT / name) != expected:
            raise ValueError(f'frozen_source_or_input_changed: {name}')
    return manifest


def scope():
    selection = read(SELECTION)
    questions = read(QUESTIONS)['test']
    if sha(QUESTIONS) != selection['answer_free_questions_sha256']:
        raise ValueError('question_projection_changed')
    selected = {r['id']: r for r in selection['splits']['test']}
    if len(questions) != 570 or len(selected) != 570 or {q['id'] for q in questions} != set(selected):
        raise ValueError('development_scope_mismatch')
    for q in questions:
        s = selected[q['id']]
        if 'ground_truth' in q or q['dataset'] != 'scannet' or (q['scene_name'], q['question_type']) != (s['scene_id'], s['question_type']):
            raise ValueError('answer_free_identity_mismatch')
    counts = Counter(q['question_type'] for q in questions if q['question_type'] in TASKS)
    if counts != COUNTS:
        raise ValueError('task_counts_changed')
    return sorted(questions, key=lambda q: q['id'])


def candidate_record(row):
    unique = row['estimates']['V_unique']
    if unique['covered'] and (not math.isfinite(unique['answer']) or unique['answer'] < 0):
        raise ValueError('invalid_covered_tool_answer')
    result = dict(qid=row['qid'], scene_id=row['scene_id'], question_type=row['question_type'],
                  unique=unique, candidates=[], mode='not_distance')
    if row['question_type'] != 'object_abs_distance':
        return result
    if unique['covered']:
        return dict(result, mode='unique')
    cats = row['categories']
    components = [cat['components'] for cat in cats]
    if len(components) != 2 or not all(components) or not any(len(c) > 1 for c in components):
        return dict(result, mode='unmatched_or_rejected', reason=unique.get('reason'))
    pairs = []
    for a in components[0]:
        for b in components[1]:
            pairs.append(dict(index=len(pairs), distance=base.box_distance(a, b),
                              component_ids=[a['component_id'], b['component_id']],
                              member_ids=[a['member_ids'], b['member_ids']],
                              shared_source_ids=sorted(set(a['member_ids']) & set(b['member_ids']))))
    return dict(result, mode='multiple', candidates=pairs)


def build():
    verify()
    if (OUT / 'candidates.json').exists():
        check_hash_sidecar(OUT / 'candidates.json', OUT / 'candidates.sha256')
        return read(OUT / 'candidates.json')
    questions = scope()
    tool = read(TOOL_DIR / 'tool_answers.json')
    if tool['reference_values_read'] or tool['model_results_read']:
        raise ValueError('tool_construction_not_answer_free')
    rows = {r['qid']: r for r in tool['rows']}
    if len(tool['rows']) != 570 or set(rows) != {q['id'] for q in questions}:
        raise ValueError('tool_scope_mismatch')
    candidates = []
    for q in questions:
        r = rows[q['id']]
        if (r['scene_id'], r['question_type'], r['question_sha256']) != (
                q['scene_name'], q['question_type'], hashlib.sha256(q['question'].encode()).hexdigest()):
            raise ValueError('tool_question_identity_mismatch')
        if q['question_type'] in TASKS:
            candidates.append(candidate_record(r))
    data = dict(at=now(), reference_values_read=False, model_answers_read=False,
                source_sha256=sha(TOOL_DIR / 'tool_answers.json'), rows=candidates)
    write_new(OUT / 'candidates.json', data)
    write_new(OUT / 'candidates.sha256', sha(OUT / 'candidates.json') + '  candidates.json\n')
    event('answer_free_candidates', rows=len(candidates), candidates_sha256=sha(OUT / 'candidates.json'))
    return data


def numeric(answer, task):
    return scoring.parsed_answer(answer, task)


def positive(value):
    return value is not None and math.isfinite(value) and value > 0


def finite_answer(value):
    if not math.isfinite(value):
        raise ValueError('nonfinite_method_output')
    return str(value)


def fit_coefficient(rows):
    used, excluded, ratios = [], [], []
    for r in rows:
        if not positive(r['target']):
            raise ValueError('nonpositive_or_nonfinite_reference')
        if positive(r['prediction']):
            used.append(r['qid'])
            ratios.append(math.log(r['prediction']) - math.log(r['target']))
        else:
            excluded.append(dict(qid=r['qid'], reason='nonpositive_or_invalid_prediction'))
    median = statistics.median(ratios) if ratios else None
    coefficient = math.exp(-median) if ratios else 1.0
    if not math.isfinite(coefficient) or coefficient <= 0:
        raise ValueError('invalid_coefficient')
    return dict(coefficient=coefficient, median_log_ratio=median,
                valid_training_ids=used, excluded_training=excluded,
                n_valid=len(used), n_excluded=len(excluded),
                reason=None if ratios else 'no_valid_training_pairs')


def loso(rows):
    """One model/task at a time. Targets of ALL same-scene rows are excluded."""
    corrected, folds = {}, {}
    for scene in sorted({r['scene_id'] for r in rows}):
        train = [r for r in rows if r['scene_id'] != scene]
        heldout = [r for r in rows if r['scene_id'] == scene]
        fit = fit_coefficient(train)
        folds[scene] = dict(fit, heldout_scene=scene, heldout_ids=[r['qid'] for r in heldout],
                            all_training_ids=[r['qid'] for r in train])
        for r in heldout:
            valid = positive(r['prediction'])
            answer = finite_answer(fit['coefficient'] * r['prediction']) if valid else r['raw_answer']
            corrected[r['qid']] = dict(answer=answer, coefficient=fit['coefficient'],
                                       reason='loso_corrected' if valid else 'nonpositive_or_invalid_prediction',
                                       heldout_scene=scene)
    return corrected, folds, dict(fit_coefficient(rows), usage='full_development_only_not_for_current_scores')


def geometric(a, b):
    if not all(math.isfinite(v) and v >= 0 for v in (a, b)):
        raise ValueError('invalid_geometric_input')
    value = math.sqrt(a) * math.sqrt(b)
    if not math.isfinite(value):
        raise ValueError('nonfinite_geometric_output')
    return value


def fuse(raw_answer, corrected_answer, task, unique, corrected=False):
    if not unique['covered']:
        return dict(answer=raw_answer, reason='tool_uncovered_raw_fallback')
    tool = unique['answer']
    p = numeric(corrected_answer if corrected else raw_answer, task)
    if p is None or p < 0:
        return dict(answer=raw_answer, reason='invalid_or_negative_model_raw_fallback')
    return dict(answer=finite_answer(geometric(tool, p)), reason='geometric_fusion',
                tool=tool, model_value=p)


def choose_candidate(candidates, p):
    if not candidates or not positive(p):
        return None
    return min(candidates, key=lambda c: abs(math.log(c['distance']) - math.log(p))
               if c['distance'] > 0 else math.inf)


def instance_predictions(raw_answer, pool):
    methods = ('C1', 'C2', 'C3')
    if pool['mode'] == 'unique':
        return {m: dict(answer=finite_answer(pool['unique']['answer']), reason='unique_tool_direct') for m in methods}
    if pool['mode'] != 'multiple':
        return {m: dict(answer=raw_answer, reason='no_candidate_raw_fallback') for m in methods}
    p = numeric(raw_answer, 'object_abs_distance')
    chosen = choose_candidate(pool['candidates'], p)
    if chosen is None:
        return {m: dict(answer=raw_answer, reason='nonpositive_or_invalid_prediction') for m in methods}
    d = chosen['distance']
    ratio = d / p
    accept = .5 <= ratio <= 2
    trace = dict(candidate_index=chosen['index'], candidate_distance=d,
                 candidate_component_ids=chosen['component_ids'], model_value=p,
                 ratio=ratio if math.isfinite(ratio) else None, ratio_overflow=not math.isfinite(ratio),
                 gate_accept=accept)
    return dict(C1=dict(trace, answer=finite_answer(d), reason='nearest_log_candidate'),
                C2=dict(trace, answer=finite_answer(d) if accept else raw_answer,
                        reason='candidate_within_factor2' if accept else 'outside_factor2_raw_fallback'),
                C3=dict(trace, answer=finite_answer(geometric(d, p)) if accept else raw_answer,
                        reason='accepted_candidate_geometric' if accept else 'outside_factor2_raw_fallback'))


def oracle_prediction(raw_answer, pool, target):
    if not positive(target):
        raise ValueError('invalid_oracle_target')
    if pool['mode'] == 'unique':
        return dict(answer=finite_answer(pool['unique']['answer']), reason='unique_tool_direct')
    if pool['mode'] != 'multiple':
        return dict(answer=raw_answer, reason='no_candidate_raw_fallback')
    chosen = min(pool['candidates'], key=lambda c: abs(c['distance'] - target) / target)
    return dict(answer=finite_answer(chosen['distance']), reason='oracle_min_relative_error',
                candidate_index=chosen['index'])


def prepare_predictions(records, pools):
    """Records contain only the permitted dev references; C/B1 never receive them."""
    predictions, fold_coefficients, final_coefficients = [], {}, {}
    for model in MODELS:
        fold_coefficients[model], final_coefficients[model] = {}, {}
        for task in TASKS:
            group = [r for r in records if r['model'] == model and r['question_type'] == task]
            corrected, folds, final = loso(group)
            fold_coefficients[model][task], final_coefficients[model][task] = folds, final
            for r in group:
                qid, raw = r['qid'], r['raw_answer']
                pool = pools[qid]
                methods = dict(A=corrected[qid],
                               B1=fuse(raw, corrected[qid]['answer'], task, pool['unique']),
                               B2=fuse(raw, corrected[qid]['answer'], task, pool['unique'], corrected=True))
                if task == 'object_abs_distance':
                    methods.update(instance_predictions(raw, pool))
                predictions.append(dict(qid=qid, model=model, scene_id=r['scene_id'], question_type=task,
                                        baseline_answer=raw, baseline_numeric=r['prediction'],
                                        candidate_mode=pool['mode'], unique_covered=pool['unique']['covered'], methods=methods))
    return predictions, fold_coefficients, final_coefficients


def load_records(questions):
    event('reference_and_model_access', allowed_ids=[q['id'] for q in questions],
          candidates_sha256=sha(OUT / 'candidates.json'), freeze_sha256=sha(OUT / 'freeze.json'),
          source_reference=str(REFERENCES.relative_to(ROOT)), groups=list(MODELS))
    import pyarrow.parquet as pq
    ids = {q['id'] for q in questions}
    with REFERENCES.open('rb') as handle:
        reference_rows = pq.read_table(handle, columns=['id', 'dataset', 'scene_name', 'question_type', 'ground_truth'],
                                       filters=[('id', 'in', sorted(ids))]).to_pylist()
    refs = {r['id']: r for r in reference_rows}
    if len(reference_rows) != 570 or set(refs) != ids:
        raise ValueError('reference_scope_mismatch')
    raw = read(MODEL_ANSWERS)
    predictions = {}
    for model in MODELS:
        group = raw[model]
        if len(group) != 570 or {r['qid'] for r in group} != ids:
            raise ValueError('model_scope_mismatch')
        # Do not propagate or inspect any stored score or other group.
        predictions[model] = {r['qid']: {k: r[k] for k in ('qid', 'scene_id', 'question_type', 'answer')} for r in group}
    del raw
    records = []
    for q in questions:
        ref = refs[q['id']]
        if (ref['dataset'], ref['scene_name'], ref['question_type']) != (q['dataset'], q['scene_name'], q['question_type']):
            raise ValueError('reference_identity_mismatch')
        for model in MODELS:
            pred = predictions[model][q['id']]
            if (pred['scene_id'], pred['question_type']) != (q['scene_name'], q['question_type']) or not isinstance(pred['answer'], str):
                raise ValueError('model_identity_or_answer_mismatch')
            if q['question_type'] in TASKS:
                target = float(ref['ground_truth'])
                if not positive(target):
                    raise ValueError('invalid_metric_target')
                records.append(dict(qid=q['id'], scene_id=q['scene_name'], question_type=q['question_type'],
                                    model=model, raw_answer=pred['answer'],
                                    prediction=numeric(pred['answer'], q['question_type']), target=target))
    return records


def decision(delta, lower):
    return delta >= .03 and lower > 0


def comparison(group, method):
    differences = [r['methods'][method]['score'] - r['baseline_mra'] for r in group]
    c = base.paired_ci(differences, [r['scene_id'] for r in group], reps=1000)
    return dict(n=len(group), scenes=len({r['scene_id'] for r in group}),
                mra=statistics.mean(r['methods'][method]['score'] for r in group),
                baseline_mra=statistics.mean(r['baseline_mra'] for r in group),
                comparison=c, passes=decision(c['difference'], c['ci95'][0]),
                reasons=dict(Counter(r['methods'][method]['reason'] for r in group)))


def evaluate(predictions, records, pools):
    targets = {(r['model'], r['qid']): r['target'] for r in records}
    rows = []
    for r in predictions:
        task, qid, model = r['question_type'], r['qid'], r['model']
        target = targets[model, qid]
        baseline = scoring.score(r['baseline_answer'], task, target)
        methods = {m: dict(value, score=scoring.score(value['answer'], task, target)) for m, value in r['methods'].items()}
        oracle = None
        if task == 'object_abs_distance':
            oracle = oracle_prediction(r['baseline_answer'], pools[qid], target)
            oracle['score'] = scoring.score(oracle['answer'], task, target)
        rows.append(dict(r, ground_truth=target, baseline_mra=baseline, methods=methods, oracle=oracle))
    summaries, oracle_summaries = {}, {}
    for model in MODELS:
        summaries[model] = {}
        for task in TASKS:
            group = [r for r in rows if r['model'] == model and r['question_type'] == task]
            methods = METHODS if task == 'object_abs_distance' else METHODS[:3]
            summaries[model][task] = {m: comparison(group, m) for m in methods}
        distances = [r for r in rows if r['model'] == model and r['question_type'] == 'object_abs_distance']
        oracle_summaries[model] = {}
        for subset, group in [('all_distance', distances), ('multiple_components', [r for r in distances if r['candidate_mode'] == 'multiple'])]:
            oracle_summaries[model][subset] = dict(n=len(group),
                candidate_covered=sum(r['candidate_mode'] in ('unique', 'multiple') for r in group),
                oracle_mra=statistics.mean(r['oracle']['score'] for r in group) if group else None,
                baseline_mra=statistics.mean(r['baseline_mra'] for r in group) if group else None,
                methods={m: comparison(group, m) for m in METHODS[3:]} if group else {})
    diagnostics = dict(
        candidate_modes=dict(Counter(p['mode'] for p in pools.values() if p['question_type'] == TASKS[0])),
        candidate_pairs=sum(len(p['candidates']) for p in pools.values()),
        zero_distance_pairs=sum(c['distance'] == 0 for p in pools.values() for c in p['candidates']),
        shared_source_id_pairs=sum(bool(c['shared_source_ids']) for p in pools.values() for c in p['candidates']),
        invalid_model_predictions=sum(r['baseline_numeric'] is None for r in rows),
        nonpositive_model_predictions=sum(r['baseline_numeric'] is not None and r['baseline_numeric'] <= 0 for r in rows),
        unique_coverage={task: sum(p['unique']['covered'] for p in pools.values() if p['question_type'] == task) for task in TASKS})
    scores = dict(at=now(), summaries=summaries, oracle=oracle_summaries, diagnostics=diagnostics,
                  seed=0, bootstrap_reps=1000, model_api_calls=0, cost_cny=0,
                  question_count=570, evaluated_numeric_questions=len(pools),
                  criterion='full-task gain >= .03 and question-bootstrap CI lower > 0; q36 primary, q3 auxiliary',
                  official_commit=scoring.OFFICIAL_COMMIT,
                  denominators='all 83 distance / 108 size / 14 area; no correctness-based exclusions',
                  ci_scope='fixed LOSO out-of-fold differences; not refitting within bootstrap',
                  no_confirmation_claim=True)
    return scores, rows


TASK_LABELS = dict(zip(TASKS, ('距离', '尺寸', '面积')))


def ci_text(interval):
    return f'[{100*interval[0]:+.2f}, {100*interval[1]:+.2f}]'


def report(scores, finals):
    lines = ['# offline_fusion_v1：开发集离线融合', '',
             '仅使用vsi_v2的570道开发题；本表评估距离83题、尺寸108题、面积14题。q36 = qwen3.6-plus-2026-04-02，q3 = qwen3-vl-plus。MRA为0–100，差值与CI单位为分。A/B2使用留一场景预测。', '',
             '| 题型（题数） | 方法 | 模型 | 基线MRA | 方法MRA | 差值 | 按题95% CI | 按场景95% CI | 开发筛选 |',
             '|---|---|---|---:|---:|---:|---|---|---|']
    passed = []
    for task in TASKS:
        for method in (METHODS if task == TASKS[0] else METHODS[:3]):
            for model in MODELS:
                row = scores['summaries'][model][task][method]
                c = row['comparison']
                label = '值得带去新数据确证' if row['passes'] else '不通过'
                if model.startswith('q3_'):
                    label += '（q3旁证）'
                elif row['passes']:
                    passed.append(f'{TASK_LABELS[task]} {method}')
                lines.append(f'| {TASK_LABELS[task]}（{row["n"]}） | {method} | {model.split("_")[0]} | {100*row["baseline_mra"]:.2f} | {100*row["mra"]:.2f} | {100*c["difference"]:+.2f} | {ci_text(c["ci95"])} | {ci_text(c["scene_ci95"])} | {label} |')
    lines += ['', '判定：相对各自基线提高≥3分，且按题CI下限>0；q36是主要筛选，q3仅旁证。q36达到门槛：' + ('、'.join(passed) if passed else '无') + '。', '',
              '**这些都是开发集结果，不能当作确证。** 多方法筛选未作多重比较校正；CI对固定的LOSO预测重采样，不包含重新拟合与选择方法的不确定性。按场景CI仅作敏感性分析，面积只有14题。', '',
              '## A：全开发集最终系数（仅供未来新数据使用）', '',
              '| 题型 | 模型 | 最终系数 c | 有效拟合题 | 排除题 |', '|---|---|---:|---:|---:|']
    for task in TASKS:
        for model in MODELS:
            f = finals[model][task]
            lines.append(f'| {TASK_LABELS[task]} | {model.split("_")[0]} | {f["coefficient"]:.8f} | {f["n_valid"]} | {f["n_excluded"]} |')
    lines += ['', '此表不是本轮打分用的系数。每个LOSO折排除了整个待评场景；全部训练ID、排除原因与系数见fold_coefficients.json，完整精度最终系数见final_coefficients.json。', '',
              '## 方法及候选上限', '',
              'A为LOSO偏差校正；B1为工具与原答案的几何平均；B2改用LOSO校正答案。B1/B2在未覆盖题上都回退原答案。C1为模型辅助选最近log距离候选；C2加两倍门控；C3对门控接受的候选与原答案取几何平均。唯一匹配题的三个C版本都直接用V_unique。', '',
              '| 模型 | 距离子集 | 题数 | 有候选题数 | 基线MRA | 候选神谕MRA |', '|---|---|---:|---:|---:|---:|']
    for model in MODELS:
        for subset, r in scores['oracle'][model].items():
            lines.append(f'| {model.split("_")[0]} | {subset} | {r["n"]} | {r["candidate_covered"]} | {100*r["baseline_mra"]:.2f} | {100*r["oracle_mra"]:.2f} |')
    d = scores['diagnostics']
    lines += ['', '神谕使用参考选择相对误差最小候选，仅说明候选选择上限；它不是方法、不参加筛选，也不保证高于允许原模型回退或融合的C2/C3。多分量子集的C成绩见scores.json，不替代全部83题的主分母。', '',
              f'唯一工具覆盖：距离{d["unique_coverage"][TASKS[0]]}/83、尺寸{d["unique_coverage"][TASKS[1]]}/108、面积{d["unique_coverage"][TASKS[2]]}/14。距离候选模式：{json.dumps(d["candidate_modes"], ensure_ascii=False)}。多分量笛卡尔积共{d["candidate_pairs"]}对，其中零距离{d["zero_distance_pairs"]}对、共享来源实例ID {d["shared_source_id_pairs"]}对；按冻结规则全部保留。', '',
              f'两模型目标任务合计无效预测{d["invalid_model_predictions"]}条、非正预测{d["nonpositive_model_predictions"]}条，仍保留在评估分母。逐题回退理由、候选与门控、答案和分数均已保存。', '',
              '## 范围、复现与费用', '',
              '未读取vsi_v1的483题或vsi_metric_confirm_v2新场景的结果/参考；未调用API，新增费用¥0。工具、同义词表、候选来源与官方MRA实现均保持原冻结版本。仅两个指定开发模型组的answer参与运算，已有score字段不用于本轮评估。', '',
              'PLAN.sha256先于模型/参考解析；freeze.json固定代码和输入；candidates.json在读参考前生成；predictions.json先于评分与神谕输出落盘。访问审计见events中的access_audit，测试与验证记录一并保留。', '',
              '复现：在work/gpt4scene_smoke，使用已装numpy/pyarrow/pytest的Python，依次运行 `python -B offline_fusion_v1.py freeze`、`build`、`analyze`、`validate`（每个子命令分别执行）。已有成果只校验、不覆盖。测试：`python -B -m pytest -q -p no:cacheprovider test_offline_fusion_v1.py`。需要原本机开发输入；冻结清单含其SHA256，不随本次提交原数据。', '',
              '局限：仅为开发筛选；三个题型样本量不同；工具框、同义词和合并规则有误差，零距离可能来自框相交；LOSO仅隔离本次系数拟合，工具规则本身曾用这批开发文本制定；最终全开发系数须在新数据冻结后确证。']
    return '\n'.join(lines) + '\n'


def persist_or_match(name, value):
    path = OUT / name
    if path.exists():
        if read(path) != value:
            raise ValueError(f'partial_artifact_mismatch: {name}')
    else:
        write_new(path, value)


def analyze():
    verify()
    if (OUT / 'scores.json').exists():
        validate()
        return read(OUT / 'scores.json')
    built = build()
    questions = scope()
    pools = {r['qid']: r for r in built['rows']}
    records = load_records(questions)
    predictions, folds, finals = prepare_predictions(records, pools)
    persist_or_match('fold_coefficients.json', folds)
    persist_or_match('final_coefficients.json', finals)
    persist_or_match('predictions.json', predictions)
    if (OUT / 'predictions.sha256').exists():
        check_hash_sidecar(OUT / 'predictions.json', OUT / 'predictions.sha256')
    else:
        write_new(OUT / 'predictions.sha256', sha(OUT / 'predictions.json') + '  predictions.json\n')
    event('all_method_answers_frozen_before_scoring', predictions_sha256=sha(OUT / 'predictions.json'),
          loso_uses_other_scenes_only=True, oracle_computed=False)
    scores, rows = evaluate(predictions, records, pools)
    write_new(OUT / 'per_question_results.json', rows)
    write_new(OUT / 'scores.json', scores)
    write_new(OUT / 'README.md', report(scores, finals))
    names = ('candidates.json', 'candidates.sha256', 'fold_coefficients.json', 'final_coefficients.json',
             'predictions.json', 'predictions.sha256', 'per_question_results.json', 'scores.json', 'README.md')
    write_new(OUT / 'RESULTS.sha256.json', {name: sha(OUT / name) for name in names})
    event('analysis_complete', rows=len(rows), model_api_calls=0, cost_cny=0)
    return scores


def validate():
    verify()
    for name, expected in read(OUT / 'RESULTS.sha256.json').items():
        if sha(OUT / name) != expected:
            raise ValueError(f'result_hash_mismatch: {name}')
    questions = scope()
    ids = {q['id'] for q in questions if q['question_type'] in TASKS}
    pools = {r['qid']: r for r in read(OUT / 'candidates.json')['rows']}
    preds = read(OUT / 'predictions.json')
    rows = read(OUT / 'per_question_results.json')
    if len(rows) != 410 or len(preds) != 410 or set(pools) != ids:
        raise ValueError('result_scope_mismatch')
    records = [dict(qid=r['qid'], scene_id=r['scene_id'], question_type=r['question_type'], model=r['model'],
                    raw_answer=r['baseline_answer'], prediction=r['baseline_numeric'], target=r['ground_truth']) for r in rows]
    replay, folds, finals = prepare_predictions(records, pools)
    if replay != preds or folds != read(OUT / 'fold_coefficients.json') or finals != read(OUT / 'final_coefficients.json'):
        raise ValueError('prediction_or_loso_replay_mismatch')
    scores, replay_rows = evaluate(replay, records, pools)
    saved = read(OUT / 'scores.json')
    scores.pop('at'); saved.pop('at')
    if replay_rows != rows or scores != saved or report(scores, finals) != (OUT / 'README.md').read_text():
        raise ValueError('evaluation_replay_mismatch')
    event('validation_passed', numeric_questions=205, model_question_rows=410,
          original_hashes_unchanged=True, model_api_calls=0, cost_cny=0)
    return dict(status='ok', model_api_calls=0, cost_cny=0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('freeze', 'build', 'analyze', 'validate'))
    args = parser.parse_args()
    guard = AccessGuard()
    sys.addaudithook(guard)
    try:
        with base.offline():
            result = globals()[args.action]()
        print(json.dumps(dict(action=args.action, status='ok', model_api_calls=0, cost_cny=0,
                              scored=bool(result.get('summaries'))), ensure_ascii=False))
    except Exception:
        event('failure', action_name=args.action, traceback=traceback.format_exc())
        raise
    finally:
        event('access_audit', action_name=args.action, **guard.summary())


if __name__ == '__main__':
    main()
