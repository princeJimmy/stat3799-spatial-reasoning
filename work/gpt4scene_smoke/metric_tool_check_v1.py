"""Offline, frozen Mask3D metric check. No model client or credential access.

Build writes answer-free geometry before score can open the allowed references.
The protected debiased annotation file is never opened by this module.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import socket
import statistics
import traceback
from unittest.mock import patch
from zoneinfo import ZoneInfo

import numpy as np
import vsi_v1_scoring as scoring

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/metric_tool_check_v1'
SELECTION = ROOT / 'results/vsi_v2/selection.json'
PROTECTED = ROOT / 'results/vsi_v1/selection.json'
QUESTIONS = ROOT / 'results/vsi_v2/local_data/questions.json'
OBJECTS = ROOT / 'results/vsi_objlist_v1/object_lists.json'
ATTRS = ROOT / 'results/protocol_revision_v2/metadata_sources/GPT4Scene-Val-Annotation_scannet_mask3d_val_attributes.pt'
MODELS = ROOT / 'results/vsi_objlist_v1/paired_scores.json'
REFERENCES = ROOT / 'results/vsi_v2/local_data/test_pruned.parquet'
TASKS = ('object_abs_distance', 'object_size_estimation', 'room_size_estimation')
BASELINES = ('q3_R_G32', 'q36_R_G32')
CONDITIONS = BASELINES + ('q3_RL', 'q36_RL', 'q3_TL', 'q36_TL')
REPS, SEED = 1000, 0
CRITERIA = {'object_abs_distance': {'coverage': .5, 'gain': .10},
            'object_size_estimation': {'coverage': .5, 'gain': .05}}


def now():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat()


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with path.open('x') as f:
        f.write(text)


def event(action, **fields):
    stamp = datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')
    write_new(OUT / 'events' / (stamp + '_' + action + '.json'), dict(at=now(), action=action, **fields))


@contextmanager
def offline():
    def blocked(*args, **kwargs):
        raise RuntimeError('Network forbidden: zero-API offline experiment')
    with patch.object(socket.socket, 'connect', blocked), patch.object(socket.socket, 'connect_ex', blocked), patch.object(socket, 'create_connection', blocked):
        yield


def normalize(text):
    return ' '.join(str(text).split()).casefold()


def parse_question(question, task):
    text = normalize(question)
    patterns = {
        'object_abs_distance': r'measuring from the closest point of each object, what is the distance between the (.+?) and the (.+?) \(in meters\)\?',
        'object_size_estimation': r'what is the length of the longest dimension \(length, width, or height\) of the (.+?), measured in centimeters\?',
        'room_size_estimation': r'what is the size of this room \(in square meters\)\? if multiple rooms are shown, estimate the size of the combined space\.',
    }
    if task not in patterns:
        return None
    match = re.fullmatch(patterns[task], text)
    return [value.strip() for value in match.groups()] if match else None


def check_box(obj):
    for key in ('center', 'size'):
        if len(obj[key]) != 3 or not all(math.isfinite(float(v)) for v in obj[key]):
            raise ValueError('Invalid nonfinite or non-3D box')
    if any(v < 0 for v in obj['size']):
        raise ValueError('Negative box size')


def box_distance(a, b):
    check_box(a)
    check_box(b)
    gap = [max(abs(x-y) - (u+v)/2, 0) for x, y, u, v in zip(a['center'], b['center'], a['size'], b['size'], strict=True)]
    return math.sqrt(sum(g*g for g in gap))


def convex_hull_area(points):
    """Monotone-chain convex hull followed by shoelace area; collinear => 0."""
    points = sorted(set((float(x), float(y)) for x, y in points))
    if not all(math.isfinite(v) for point in points for v in point):
        raise ValueError('Nonfinite hull coordinate')
    if len(points) < 3:
        return 0.
    def cross(o, a, b):
        return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
    lower, upper = [], []
    for point in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    for point in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(hull, hull[1:]+hull[:1]))) / 2


def projected_hull_area(objects):
    corners = []
    for obj in objects:
        check_box(obj)
        x, y, _ = obj['center']
        dx, dy, _ = obj['size']
        corners.extend((x+sx*dx/2, y+sy*dy/2) for sx in (-1, 1) for sy in (-1, 1))
    return convex_hull_area(corners)


def estimate(value=None, reason=None, **extra):
    return dict(covered=value is not None, answer=value, reason=reason, **extra)


def tool_answer(question, objects, floors):
    task = question['question_type']
    result = dict(qid=question['id'], scene_id=question['scene_name'], question_type=task,
                  question_sha256=hashlib.sha256(question['question'].encode()).hexdigest(),
                  parsed_categories=[], matched_instance_ids=[], multiple_instances=False, estimates={})
    if task not in TASKS:
        return dict(result, status='not_applicable', covered=False)
    categories = parse_question(question['question'], task)
    methods = ('floor_box', 'object_hull') if task == 'room_size_estimation' else ('strict', 'relaxed')
    if categories is None:
        result['estimates'] = {name: estimate(reason='unsupported_template') for name in methods}
        return dict(result, status='unsupported_template', covered=False)
    matches = [[obj for obj in objects if obj['label'].strip().casefold() == cat] for cat in categories]
    result.update(parsed_categories=categories, matched_instance_ids=[[obj['id'] for obj in group] for group in matches],
                  multiple_instances=any(len(group) > 1 for group in matches))
    if task == 'room_size_estimation':
        areas = []
        for obj in floors:
            check_box(obj)
            areas.append(dict(id=obj['id'], area_m2=obj['size'][0]*obj['size'][1]))
        floor_value = areas[0]['area_m2'] if len(areas) == 1 else None
        result['floor_instance_areas_m2'] = areas
        result['estimates']['floor_box'] = estimate(floor_value, None if floor_value is not None else 'no_floor' if not areas else 'multiple_floor_instances', unit='m2')
        area = projected_hull_area(objects)
        result['estimates']['object_hull'] = estimate(area if area > 0 else None, None if area > 0 else 'degenerate_hull', unit='m2')
    else:
        missing = any(not group for group in matches)
        unique = all(len(group) == 1 for group in matches)
        if task == 'object_abs_distance':
            pairs = [(a, b) for a in matches[0] for b in matches[1] if a['id'] != b['id']]
            relaxed = min((box_distance(a, b) for a, b in pairs), default=None)
            unit = 'm'
        else:
            relaxed = statistics.median([100*max(obj['size']) for obj in matches[0]]) if matches[0] else None
            unit = 'cm'
        reason = 'no_exact_label_match' if missing else 'no_distinct_instance_pair' if relaxed is None else 'multiple_instances' if not unique else None
        result['estimates']['strict'] = estimate(relaxed if unique else None, reason, unit=unit)
        result['estimates']['relaxed'] = estimate(relaxed, reason if relaxed is None else None, unit=unit)
    primary = 'object_hull' if task == 'room_size_estimation' else 'strict'
    return dict(result, status='computed', covered=result['estimates'][primary]['covered'])


def load_scope():
    selected, protected = read(SELECTION), read(PROTECTED)
    rows = selected['splits']['test']
    ids = {r['id'] for r in rows}
    forbidden = {r['id'] for split in protected['splits'].values() for r in split}
    if len(rows) != 570 or len(ids) != 570 or len(protected['splits']['test']) != 483 or ids & forbidden:
        raise ValueError('Selected/protected split identity mismatch')
    if sha(QUESTIONS) != selected['answer_free_questions_sha256']:
        raise ValueError('Answer-free projection changed')
    questions = read(QUESTIONS)['test']
    if {q['id'] for q in questions} != ids or len(questions) != 570 or any('ground_truth' in q for q in questions):
        raise ValueError('Invalid answer-free question scope')
    expected = {r['id']: r for r in rows}
    for q in questions:
        e = expected[q['id']]
        if (q['scene_name'], q['question_type'], q['dataset']) != (e['scene_id'], e['question_type'], 'scannet'):
            raise ValueError('Question identity mismatch')
    return sorted(questions, key=lambda q: q['id']), forbidden


def verify_reference_partition(path, ids, forbidden):
    """Only ID is projected here; reject protected IDs before ground_truth access."""
    import pyarrow.parquet as pq
    rows = pq.read_table(path, columns=['id'])['id'].to_pylist()
    present = set(rows)
    if len(rows) != len(present) or present & forbidden or ids & forbidden or not ids <= present:
        raise ValueError('Reference partition isolation failed; no ground_truth was read')
    return dict(partition_rows=len(rows), allowed_ids=len(ids), protected_ids=len(forbidden), protected_overlap=0)


def freeze():
    plan_digest = (OUT/'PLAN.sha256').read_text().split()[0]
    if sha(OUT/'PLAN.md') != plan_digest:
        raise ValueError('PLAN changed before freeze')
    if (OUT/'freeze.json').exists():
        return verify_freeze()
    if (OUT/'tool_answers.json').exists() or (OUT/'scores.json').exists():
        raise ValueError('Outputs precede freeze')
    questions, forbidden = load_scope()
    lists = read(OBJECTS)
    if sha(ATTRS) != lists['source_sha256']:
        raise ValueError('Mask3D source differs from object-list source')
    source_hash = read(SELECTION)['sources'][str(REFERENCES)]
    if sha(REFERENCES) != source_hash:
        raise ValueError('Pinned full-config pruned partition changed')
    isolation = verify_reference_partition(REFERENCES, {q['id'] for q in questions}, forbidden)
    write_new(OUT/'README.pre_analysis.md', (OUT/'README.md').read_text())
    sources = [Path(__file__), ROOT/'test_metric_tool_check_v1.py', ROOT/'vsi_v1_scoring.py',
               SELECTION, PROTECTED, QUESTIONS, OBJECTS, ATTRS, MODELS, REFERENCES]
    sources += [OUT/name for name in ('PLAN.md', 'PLAN.sha256', 'DEV_SET_DECLARATION.md', 'README.pre_analysis.md')]
    manifest = dict(at=now(), plan_sha256=plan_digest, sources={str(p): sha(p) for p in sources},
                    criteria=CRITERIA, seed=SEED, bootstrap_reps=REPS, isolation=isolation,
                    questions=570, scenes=len({q['scene_name'] for q in questions}),
                    task_counts=dict(Counter(q['question_type'] for q in questions)), model_api_calls=0,
                    reference_values_read=False, tool_answers_computed=False)
    write_new(OUT/'freeze.json', manifest)
    write_new(OUT/'freeze.sha256', sha(OUT/'freeze.json')+'  freeze.json\n')
    return manifest


def verify_freeze():
    if sha(OUT/'freeze.json') != (OUT/'freeze.sha256').read_text().split()[0]:
        raise ValueError('Freeze manifest changed')
    manifest = read(OUT/'freeze.json')
    for path, expected in manifest['sources'].items():
        if sha(path) != expected:
            raise ValueError('Frozen source changed: '+Path(path).name)
    if manifest['criteria'] != CRITERIA or manifest['seed'] != SEED or manifest['bootstrap_reps'] != REPS:
        raise ValueError('Frozen analysis settings changed')
    return manifest


def build():
    verify_freeze()
    if (OUT/'tool_answers.json').exists():
        if sha(OUT/'tool_answers.json') != (OUT/'tool_answers.sha256').read_text().split()[0]:
            raise ValueError('Existing tool answers changed')
        return read(OUT/'tool_answers.json')
    import torch
    questions, _ = load_scope()
    lists = read(OBJECTS)['lists']
    scenes = {q['scene_name'] for q in questions}
    attrs = torch.load(ATTRS, weights_only=True, map_location='cpu')
    floors, scene_metadata = {}, {}
    for scene in sorted(scenes):
        objects = lists[scene]
        if len({o['id'] for o in objects}) != len(objects):
            raise ValueError('Duplicate listed object ID')
        for obj in objects:
            check_box(obj)
        raw = attrs[scene]
        floor_ids = [n for n, label in enumerate(raw['objects']) if str(label).strip().casefold() == 'floor']
        floor_objects = []
        for n in floor_ids:
            if n < len(raw['locs']):
                loc = raw['locs'][n].tolist()
                floor_objects.append(dict(id=n, label='floor', center=loc[:3], size=loc[3:]))
        floors[scene] = floor_objects
        scene_metadata[scene] = dict(listed_objects=len(objects), floor_label_ids=floor_ids,
                                     floor_box_ids=[o['id'] for o in floor_objects])
    result = dict(at=now(), model_api_calls=0, reference_values_read=False, model_results_read=False,
                  frozen_plan_sha256=sha(OUT/'PLAN.md'), scenes=scene_metadata,
                  rows=[tool_answer(q, lists[q['scene_name']], floors[q['scene_name']]) for q in questions])
    write_new(OUT/'tool_answers.json', result)
    write_new(OUT/'tool_answers.sha256', sha(OUT/'tool_answers.json')+'  tool_answers.json\n')
    return result


def load_references(questions, forbidden, path=REFERENCES):
    import pyarrow.parquet as pq
    ids = {q['id'] for q in questions}
    verify_reference_partition(path, ids, forbidden)
    columns = ['id', 'dataset', 'scene_name', 'question_type', 'ground_truth']
    rows = pq.read_table(path, columns=columns, filters=[('id', 'in', sorted(ids))]).to_pylist()
    if len(rows) != len(ids) or {r['id'] for r in rows} != ids:
        raise ValueError('Reference projection mismatch')
    refs = {r['id']: r for r in rows}
    for q in questions:
        r = refs[q['id']]
        if (r['dataset'], r['scene_name'], r['question_type']) != (q['dataset'], q['scene_name'], q['question_type']):
            raise ValueError('Reference identity mismatch')
    return refs


def paired_ci(values, scenes, reps=REPS):
    values = np.asarray(values, dtype=float)
    if len(values) != len(scenes) or not np.all(np.isfinite(values)):
        raise ValueError('Invalid paired bootstrap inputs')
    if not len(values):
        return dict(n=0, scenes=0, difference=None, ci95=None, scene_ci95=None)
    rng = np.random.default_rng(SEED)
    draws = values[rng.integers(0, len(values), size=(reps, len(values)))].mean(axis=1)
    groups = [np.flatnonzero(np.asarray(scenes) == name) for name in sorted(set(scenes))]
    rng = np.random.default_rng(SEED)
    clustered = [float(values[np.concatenate([groups[k] for k in rng.integers(0, len(groups), size=len(groups))])].mean()) for _ in range(reps)]
    return dict(n=len(values), scenes=len(groups), difference=float(values.mean()),
                ci95=np.quantile(draws, [.025, .975]).tolist(), scene_ci95=np.quantile(clustered, [.025, .975]).tolist())


def method_summary(rows, method, refs, models, multi_only=False):
    covered = [r for r in rows if r['estimates'][method]['covered'] and (not multi_only or r['multiple_instances'])]
    tool_scores, model_scores, pairs = [], {m: [] for m in BASELINES}, []
    for row in covered:
        qid, task = row['qid'], row['question_type']
        target = refs[qid]['ground_truth']
        target_float = scoring.to_float(target)
        if target_float is None or not math.isfinite(target_float) or target_float <= 0:
            raise ValueError('Tool-scored target is not positive finite; no scoring adjustment allowed')
        tool = scoring.score(str(row['estimates'][method]['answer']), task, target)
        tool_scores.append(tool)
        record = dict(qid=qid, scene_id=row['scene_id'], tool_mra=tool, model_mra={})
        for model in BASELINES:
            pred = models[model][qid]
            value = scoring.score(pred['answer'], task, target)
            if not math.isclose(value, pred['score'], abs_tol=1e-12, rel_tol=0):
                raise ValueError('Stored versus official model score mismatch')
            model_scores[model].append(value)
            record['model_mra'][model] = value
        pairs.append(record)
    return dict(n_total=len(rows), n_covered=len(covered), coverage=len(covered)/len(rows) if rows else None,
                tool_mra=float(np.mean(tool_scores)) if covered else None,
                model_mra={m: float(np.mean(v)) if v else None for m, v in model_scores.items()},
                comparisons={m: paired_ci(np.asarray(tool_scores)-np.asarray(v), [r['scene_id'] for r in covered]) for m, v in model_scores.items()},
                paired_rows=pairs, multi_only=multi_only)


def direction_summary(predictions, targets):
    logs, counts = [], Counter()
    for pred, target in zip(predictions, targets, strict=True):
        if not math.isfinite(target):
            raise ValueError('Nonfinite reference')
        if target <= 0:
            counts['nonpositive_target'] += 1
        if pred is None:
            counts['invalid_prediction'] += 1
            continue
        counts['finite_predictions'] += 1
        counts['over' if pred > target else 'under' if pred < target else 'equal'] += 1
        if pred == 0:
            counts['zero_prediction'] += 1
        if pred < 0:
            counts['negative_prediction'] += 1
        if pred > 0 and target > 0:
            logs.append(math.log(pred)-math.log(target))
    q = np.quantile(logs, [.25, .5, .75]).tolist() if logs else [None]*3
    return dict(n=len(targets), log_n=len(logs), log_q1=q[0], log_median=q[1], log_q3=q[2],
                log_iqr=q[2]-q[0] if logs else None,
                **{k: counts[k] for k in ('finite_predictions', 'over', 'under', 'equal', 'zero_prediction', 'negative_prediction', 'nonpositive_target', 'invalid_prediction')})


def closeness(rows, models):
    paired, excluded = [], []
    for row in rows:
        qid = row['qid']
        e = row['estimates']['strict']
        rl = scoring.parsed_answer(models['q36_RL'][qid]['answer'], row['question_type'])
        base = scoring.parsed_answer(models['q36_R_G32'][qid]['answer'], row['question_type'])
        if not e['covered']:
            reason = 'tool_not_covered'
        elif e['answer'] <= 0:
            reason = 'tool_not_positive'
        elif rl is None or rl < 0:
            reason = 'RL_invalid_or_negative'
        elif base is None or base <= 0:
            reason = 'baseline_invalid_or_nonpositive'
        else:
            reason = None
        if reason:
            excluded.append(dict(qid=qid, reason=reason))
            continue
        a, b = abs(rl-e['answer'])/e['answer'], abs(rl-base)/base
        nearer = 'tie' if math.isclose(a, b, rel_tol=0, abs_tol=1e-12) else 'tool' if a < b else 'baseline'
        paired.append(dict(qid=qid, tool_answer=e['answer'], q36_RL=rl, q36_R_G32=base,
                           relative_to_tool=a, relative_to_baseline=b, closer=nearer))
    return dict(n=len(paired), median_relative_to_tool=statistics.median(r['relative_to_tool'] for r in paired) if paired else None,
                median_relative_to_baseline=statistics.median(r['relative_to_baseline'] for r in paired) if paired else None,
                closer_counts={k: sum(r['closer'] == k for r in paired) for k in ('tool', 'baseline', 'tie')},
                exclusion_counts=dict(Counter(r['reason'] for r in excluded)), excluded=excluded, paired_rows=paired,
                interpretation='Descriptive answer proximity; cannot establish whether the model internally ignored the list.')


def assess(task, summary):
    criterion = CRITERIA[task]
    gain = summary['comparisons']['q36_R_G32']['difference']
    return dict(coverage=summary['coverage'], gain_vs_q36=gain, threshold=criterion,
                passed=summary['coverage'] >= criterion['coverage'] and gain is not None and gain >= criterion['gain'])


def analyze(tool, questions, refs, models):
    by_task = {task: [row for row in tool['rows'] if row['question_type'] == task] for task in TASKS}
    results = {}
    for task, rows in by_task.items():
        methods = ('floor_box', 'object_hull') if task == 'room_size_estimation' else ('strict', 'relaxed')
        summaries = {method: method_summary(rows, method, refs, models) for method in methods}
        if task != 'room_size_estimation':
            summaries['relaxed_multi_only'] = method_summary(rows, 'relaxed', refs, models, True)
        results[task] = dict(methods=summaries, n=len(rows), multi_instance_questions=sum(r['multiple_instances'] for r in rows),
                            unsupported_templates=sum(r['status'] == 'unsupported_template' for r in rows),
                            no_match_questions=sum(any(not ids for ids in r['matched_instance_ids']) for r in rows),
                            main_reasons=dict(Counter(r['estimates'][methods[0]]['reason'] or 'covered' for r in rows)))
    decisions = {task: assess(task, results[task]['methods']['strict']) for task in CRITERIA}
    conclusion = 'Mask3D 度量不足以支撑该路线' if not any(d['passed'] for d in decisions.values()) else '达到预设门槛的任务：'+', '.join(t for t, d in decisions.items() if d['passed'])
    directions = {}
    for task in TASKS + ('object_counting',):
        subset = [q for q in questions if q['question_type'] == task]
        targets = [float(refs[q['id']]['ground_truth']) for q in subset]
        directions[task] = {m: direction_summary([scoring.parsed_answer(models[m][q['id']]['answer'], task) for q in subset], targets) for m in BASELINES}
    return dict(at=now(), question_count=len(questions), model_api_calls=0, cost_cny=0,
                scoring_module='vsi_v1_scoring.py', official_commit=scoring.OFFICIAL_COMMIT,
                seed=SEED, bootstrap_reps=REPS, A=results, B=directions, C=closeness(by_task['object_abs_distance'], models),
                decisions=decisions, conclusion=conclusion, protected_reference_answers_read=False,
                tool_answers_sha256=sha(OUT/'tool_answers.json'))


def report(result):
    def num(x, scale=1):
        return 'NA' if x is None else f'{x*scale:.2f}'
    def ci(value):
        return 'NA' if value is None else '['+', '.join(num(v, 100) for v in value)+']'
    lines = ['# metric_tool_check_v1', '', f'结论：**{result["conclusion"]}**。零模型API调用，费用¥0。',
             '只分析已声明为开发集的vsi_v2正式570题；未读取vsi_v1保留题参考答案。得分0–100，差值为分。', '',
             '## 预先固定的判定标准', '',
             '- 距离：主版本覆盖率≥50%，且工具MRA比q36_R_G32高≥10分。',
             '- 尺寸：主版本覆盖率≥50%，且工具MRA比q36_R_G32高≥5分。',
             '- 面积仅14题，仅描述；宽松版本不参与主判定。两项均不通过时结论为“Mask3D 度量不足以支撑该路线”，不调整规则重算。',
             '- 阈值使用未四舍五入点估计；每项bootstrap 1000次、seed=0。详见PLAN.md及冻结哈希。', '',
             '## A. 工具度量', '', '| 任务 | 版本 | 覆盖/总题 | 覆盖率% | 工具MRA | q3原图MRA | q36原图MRA |',
             '|---|---|---:|---:|---:|---:|---:|']
    for task, entry in result['A'].items():
        for method, row in entry['methods'].items():
            lines.append(f'| {task} | {method} | {row["n_covered"]}/{row["n_total"]} | {num(row["coverage"],100)} | {num(row["tool_mra"],100)} | {num(row["model_mra"][BASELINES[0]],100)} | {num(row["model_mra"][BASELINES[1]],100)} |')
    lines += ['', 'strict为主版本；relaxed是宽松版本全部覆盖题；relaxed_multi_only仅含多实例且宽松可计算的题。各行模型与工具使用同一批题。', '',
              '| 任务 | 版本 | 对照 | 配对差值 | 按题95% CI | 按场景聚类95% CI |', '|---|---|---|---:|---|---|']
    for task, entry in result['A'].items():
        for method, row in entry['methods'].items():
            for model, v in row['comparisons'].items():
                lines.append(f'| {task} | {method} | {model} | {num(v["difference"],100)} | {ci(v["ci95"])} | {ci(v["scene_ci95"])} |')
    lines += ['', '| 任务 | 多实例题 | 至少一类无精确匹配 | 模板不支持 | 判定 |', '|---|---:|---:|---:|---|']
    for task, row in result['A'].items():
        decision = '仅描述' if task not in result['decisions'] else '通过' if result['decisions'][task]['passed'] else '不通过'
        lines.append(f'| {task} | {row["multi_instance_questions"]} | {row["no_match_questions"]} | {row["unsupported_templates"]} | {decision} |')
    lines += ['', '45个场景无标签精确为floor的预测实例；floor_box未覆盖，未以shower floor代替。凸包使用已清洗清单中所有物体框的投影角点。', '',
              '## B. 模型误差方向', '', 'log为自然对数；只对预测和真值均正的题计算，不加epsilon。高低估使用所有有限数值预测。', '',
              '| 任务 | 模型 | 总题/有效log | log中位数 | Q1 | Q3 | IQR | 高估 | 低估 | 相等 | 无效预测 | 零预测 | 负预测 | 非正真值 |',
              '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for task, models in result['B'].items():
        for model, v in models.items():
            lines.append(f'| {task} | {model} | {v["n"]}/{v["log_n"]} | {num(v["log_median"])} | {num(v["log_q1"])} | {num(v["log_q3"])} | {num(v["log_iqr"])} | {v["over"]} | {v["under"]} | {v["equal"]} | {v["invalid_prediction"]} | {v["zero_prediction"]} | {v["negative_prediction"]} | {v["nonpositive_target"]} |')
    c = result['C']
    lines += ['', '## C. q36图加清单答案的接近程度', '',
              f'距离主版本的公共可比较子集n={c["n"]}。相对工具答案的误差中位数为{num(c["median_relative_to_tool"],100)}%；相对q36原图答案为{num(c["median_relative_to_baseline"],100)}%。',
              f'逐题更接近工具/原图/并列：{c["closer_counts"]["tool"]}/{c["closer_counts"]["baseline"]}/{c["closer_counts"]["tie"]}。排除原因：{json.dumps(c["exclusion_counts"], ensure_ascii=False)}。',
              '这只能描述答案更接近哪一方，不能单独确认模型内部是否忽略了清单。清单提示中的坐标显示为一位小数，而本工具按输入JSON保存的两位数值计算。', '',
              '## 限制与复现', '',
              '精确类别匹配、实例歧义、预测误检漏检、AABB形状与坐标误差均影响覆盖和度量；凸包不是墙体定义的房间面积。未用参考答案挑选实例。宽松最小距离可能被重叠或错误匹配拉到0。',
              '按场景聚类CI仅反映本批覆盖场景内的不确定性；570题是开发集，结果不能作为新场景确证。',
              'tool_answers.json在参考读取前冻结；scores.json含逐题配对分数与C的逐题接近值，不包含参考答案副本。输入和代码SHA256见freeze.json；运行事件、测试日志与隔离检查均保留。',
              '命令：python -m unittest test_metric_tool_check_v1；python metric_tool_check_v1.py freeze；build；score；validate。已存在输出通过哈希校验后复用，不覆盖重算。']
    return '\n'.join(lines)+'\n'


def score():
    verify_freeze()
    if (OUT/'scores.json').exists():
        validate()
        return read(OUT/'scores.json')
    if sha(OUT/'tool_answers.json') != (OUT/'tool_answers.sha256').read_text().split()[0]:
        raise ValueError('Tool answers changed before references')
    tool = read(OUT/'tool_answers.json')
    questions, forbidden = load_scope()
    if {r['qid'] for r in tool['rows']} != {q['id'] for q in questions} or tool['reference_values_read'] or tool['model_results_read']:
        raise ValueError('Tool-stage isolation mismatch')
    event('reference_access', tool_answers_sha256=sha(OUT/'tool_answers.json'), allowed_ids=570, protected_ids=len(forbidden),
          path=str(REFERENCES), columns=['id', 'dataset', 'scene_name', 'question_type', 'ground_truth'])
    refs = load_references(questions, forbidden)
    raw = read(MODELS)
    models = {}
    for name in CONDITIONS:
        rows = raw[name]
        if len(rows) != len(questions) or {r['qid'] for r in rows} != {q['id'] for q in questions}:
            raise ValueError('Model answer scope mismatch')
        models[name] = {r['qid']: r for r in rows}
        for q in questions:
            m = models[name][q['id']]
            if (m['scene_id'], m['question_type']) != (q['scene_name'], q['question_type']):
                raise ValueError('Model answer identity mismatch')
    result = analyze(tool, questions, refs, models)
    write_new(OUT/'scores.json', result)
    (OUT/'README.md').write_text(report(result))
    write_new(OUT/'RESULTS.sha256.json', {name: sha(OUT/name) for name in ('tool_answers.json', 'tool_answers.sha256', 'scores.json', 'README.md')})
    return result


def validate():
    verify_freeze()
    for name, expected in read(OUT/'RESULTS.sha256.json').items():
        if sha(OUT/name) != expected:
            raise ValueError('Result changed: '+name)
    return dict(status='validated', model_api_calls=0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('freeze', 'build', 'score', 'validate'))
    args = p.parse_args()
    event('start', command=args.action, model_api_calls=0)
    try:
        with offline():
            result = globals()[args.action]()
        event('success', command=args.action, model_api_calls=0)
        print(json.dumps(dict(action=args.action, status='ok', conclusion=result.get('conclusion'), model_api_calls=0), ensure_ascii=False))
    except Exception as exc:
        event('failure', command=args.action, error_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc(), model_api_calls=0)
        raise


if __name__ == '__main__':
    main()
