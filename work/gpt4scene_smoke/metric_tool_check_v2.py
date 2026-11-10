"""Frozen offline category alignment / component merging / hybrid metric check.

No model client is invoked. Old metric-v1 files are used read-only. Tool answers
are frozen before the permitted development references or model answers load.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import subprocess
import traceback
from zoneinfo import ZoneInfo

import numpy as np
import metric_tool_check_v1 as base
import vsi_v1_scoring as scoring
from spatial_scoring import singular

ROOT, REPO = base.ROOT, base.ROOT.parent.parent
OUT = ROOT/'results/metric_tool_check_v2'
V1_TOOLS = ROOT/'results/metric_tool_check_v1/tool_answers.json'
VERSIONS = ('V_unique', 'V_largest')
MODELS = ('q36_R_G32', 'q3_R_G32')
TASKS = base.TASKS
SYNONYMS = {
    'sofa': ['couch'],
    'trash bin': ['trash can', 'recycling bin', 'bin'],
    'table': ['desk', 'coffee table', 'end table'],
    'bookshelf': ['shelf'],
    'refrigerator': ['mini fridge'],
    'closet': ['wardrobe'],
    'nightstand': ['end table'],
    'chair': ['armchair', 'office chair', 'folded chair', 'sofa chair'],
    'printer': ['copier'],
}
STEPS = ('exact', 'synonym', 'headword', 'unmatched')
read, sha, write_new = base.read, base.sha, base.write_new


def now():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat()


def event(action, **fields):
    stamp = datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')
    write_new(OUT/'events'/f'{stamp}_{action}.json', dict(at=now(), action=action, **fields))


def norm(label):
    return ' '.join(singular(word) for word in str(label).strip().lower().split())


def align(category, objects):
    category = norm(category)
    candidates = [o for o in objects if norm(o['label']) == category]
    step = 'exact'
    if not candidates:
        allowed = {norm(label) for label in SYNONYMS.get(category, [])}
        candidates = [o for o in objects if norm(o['label']) in allowed]
        step = 'synonym'
    if not candidates:
        candidates = [o for o in objects if norm(o['label']).split()[-1:] == [category]]
        step = 'headword'
    if not candidates:
        step = 'unmatched'
    return step, sorted(candidates, key=lambda o: o['id'])


def bounds(obj):
    base.check_box(obj)
    return ([c-s/2 for c, s in zip(obj['center'], obj['size'], strict=True)],
            [c+s/2 for c, s in zip(obj['center'], obj['size'], strict=True)])


def intersection_volume(a, b):
    alo, ahi = bounds(a)
    blo, bhi = bounds(b)
    return math.prod(max(min(x, y)-max(u, v), 0.) for x, y, u, v in zip(ahi, bhi, alo, blo, strict=True))


def merge_components(objects):
    objects = sorted(objects, key=lambda o: o['id'])
    if len({o['id'] for o in objects}) != len(objects):
        raise ValueError('Duplicate original instance ID')
    parent = list(range(len(objects)))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    edges = []
    for i, a in enumerate(objects):
        for j in range(i+1, len(objects)):
            b = objects[j]
            overlap = intersection_volume(a, b)
            distance = math.dist(a['center'], b['center'])
            if overlap > 0 or distance < .5:
                parent[find(j)] = find(i)
                edges.append(dict(ids=[a['id'], b['id']], intersection_volume=overlap, center_distance=distance))
    groups = {}
    for i, obj in enumerate(objects):
        groups.setdefault(find(i), []).append(obj)
    components = []
    for group in groups.values():
        limits = [bounds(o) for o in group]
        lower = [min(b[0][axis] for b in limits) for axis in range(3)]
        upper = [max(b[1][axis] for b in limits) for axis in range(3)]
        size = [hi-lo for lo, hi in zip(lower, upper, strict=True)]
        ids = [o['id'] for o in group]
        components.append(dict(component_id='ids_'+ '_'.join(map(str, ids)), member_ids=ids,
                               member_labels=[o['label'] for o in group], lower=lower, upper=upper,
                               center=[(lo+hi)/2 for lo, hi in zip(lower, upper, strict=True)],
                               size=size, volume=math.prod(size)))
    return sorted(components, key=lambda c: tuple(c['member_ids'])), edges


def choose(components, version):
    if version not in VERSIONS:
        raise ValueError('Unknown variant')
    if version == 'V_unique':
        return components[0] if len(components) == 1 else None
    return min(components, key=lambda c: (-c['volume'], tuple(c['member_ids']))) if components else None


def category_record(category, objects):
    step, matches = align(category, objects)
    components, edges = merge_components(matches)
    return dict(category=category, normalized_category=norm(category), alignment=step,
                matched_instance_ids=[o['id'] for o in matches], matched_labels=[o['label'] for o in matches],
                before_count=len(matches), after_count=len(components), components=components, edges=edges)


def tool_answer(q, objects):
    task = q['question_type']
    row = dict(qid=q['id'], scene_id=q['scene_name'], question_type=task,
               question_sha256=hashlib.sha256(q['question'].encode()).hexdigest(), categories=[], estimates={})
    if task not in TASKS:
        return dict(row, status='not_applicable')
    categories = base.parse_question(q['question'], task)
    if categories is None:
        row['estimates'] = {v: dict(covered=False, answer=None, selected_components=[], reason='unsupported_template') for v in VERSIONS}
        return dict(row, status='unsupported_template')
    if task == 'room_size_estimation':
        area = base.projected_hull_area(objects)
        row['estimates'] = {v: dict(covered=area > 0, answer=area if area > 0 else None, selected_components=[],
                                   reason=None if area > 0 else 'degenerate_hull', unit='m2') for v in VERSIONS}
        return dict(row, status='computed')
    row['categories'] = [category_record(category, objects) for category in categories]
    for version in VERSIONS:
        selected = [choose(c['components'], version) for c in row['categories']]
        missing = any(c['before_count'] == 0 for c in row['categories'])
        reason = 'unmatched_category' if missing else 'multiple_components' if any(c is None for c in selected) else None
        if reason is None and len(selected) == 2 and set(selected[0]['member_ids']) & set(selected[1]['member_ids']):
            reason = 'shared_source_instance'
        answer = None
        if reason is None:
            answer = base.box_distance(*selected) if task == 'object_abs_distance' else 100*max(selected[0]['size'])
        row['estimates'][version] = dict(covered=answer is not None, answer=answer, reason=reason,
                                         selected_components=[c['component_id'] if c else None for c in selected],
                                         unit='m' if task == 'object_abs_distance' else 'cm')
    return dict(row, status='computed')


def alignment_summary(rows):
    exclusive, mentions, involved = Counter(), Counter(), Counter()
    before = after = 0
    for row in rows:
        steps = [c['alignment'] for c in row['categories']]
        outcome = 'unmatched' if not steps or 'unmatched' in steps else max(steps, key=STEPS.index)
        exclusive[outcome] += 1
        mentions.update(steps)
        involved.update(set(steps))
        before += any(c['before_count'] > 1 for c in row['categories'])
        after += any(c['after_count'] > 1 for c in row['categories'])
    return dict(n=len(rows), question_exclusive={s: exclusive[s] for s in STEPS},
                category_queries={s: mentions[s] for s in STEPS}, question_any_step={s: involved[s] for s in STEPS},
                multi_before=before, multi_after=after)


def old_paths():
    return ['work/gpt4scene_smoke/metric_tool_check_v1.py', 'work/gpt4scene_smoke/test_metric_tool_check_v1.py',
            'work/gpt4scene_smoke/results/metric_tool_check_v1']


def git(*args):
    return subprocess.check_output(['git', '-C', str(REPO), *args]).decode().strip()


def freeze():
    if sha(OUT/'PLAN.md') != (OUT/'PLAN.sha256').read_text().split()[0]:
        raise ValueError('PLAN changed before implementation freeze')
    if (OUT/'freeze.json').exists():
        return verify()
    if (OUT/'tool_answers.json').exists() or (OUT/'scores.json').exists():
        raise ValueError('Outputs preceded freeze')
    questions, forbidden = base.load_scope()
    if Counter(q['question_type'] for q in questions).get(TASKS[0]) != 83 or sum(q['question_type'] == TASKS[1] for q in questions) != 108:
        raise ValueError('Question denominators changed')
    if git('diff', '--name-only', 'HEAD', '--', *old_paths()):
        raise ValueError('Metric-v1 files are already changed')
    snapshot = git('ls-tree', '-r', 'HEAD', '--', *old_paths())
    if not snapshot or 'scores.json' not in snapshot:
        raise ValueError('Incomplete v1 Git-object inventory')
    write_new(OUT/'v1_git_objects.txt', snapshot+'\n')
    files = [Path(__file__), ROOT/'test_metric_tool_check_v2.py', ROOT/'metric_tool_check_v1.py', ROOT/'spatial_scoring.py',
             ROOT/'run.py', ROOT/'vsi_v1_scoring.py', base.SELECTION, base.PROTECTED, base.QUESTIONS,
             base.OBJECTS, base.MODELS, base.REFERENCES, V1_TOOLS]
    files += [OUT/name for name in ('PLAN.md', 'PLAN.sha256', 'DEV_SET_DECLARATION.md', 'SOURCE_REVIEW_NOTE.md', 'v1_git_objects.txt')]
    settings = dict(synonyms=SYNONYMS, center_distance_threshold=.5, intersection_volume_threshold=0,
                    bootstrap_reps=1000, seed=0, gain_threshold=.03, ci_lower_strictly_positive=True)
    manifest = dict(at=now(), sources={str(p): sha(p) for p in files}, settings=settings,
                    precompute_commit=git('rev-parse', 'HEAD'), questions=len(questions), protected_ids=len(forbidden),
                    reference_values_read=False, model_results_parsed=False, model_api_calls=0)
    write_new(OUT/'freeze.json', manifest)
    write_new(OUT/'freeze.sha256', sha(OUT/'freeze.json')+'  freeze.json\n')
    return manifest


def verify():
    if sha(OUT/'freeze.json') != (OUT/'freeze.sha256').read_text().split()[0]:
        raise ValueError('Freeze manifest changed')
    manifest = read(OUT/'freeze.json')
    for path, h in manifest['sources'].items():
        if sha(path) != h:
            raise ValueError('Frozen file changed: '+Path(path).name)
    if manifest['settings']['synonyms'] != SYNONYMS:
        raise ValueError('Synonym rules changed')
    if git('diff', '--name-only', manifest['precompute_commit'], '--', *old_paths()):
        raise ValueError('Metric-v1 files changed')
    return manifest


def build():
    verify()
    if (OUT/'tool_answers.json').exists():
        if sha(OUT/'tool_answers.json') != (OUT/'tool_answers.sha256').read_text().split()[0]:
            raise ValueError('Existing tool output changed')
        return read(OUT/'tool_answers.json')
    questions, _ = base.load_scope()
    lists = read(base.OBJECTS)['lists']
    for scene in {q['scene_name'] for q in questions}:
        for obj in lists[scene]:
            base.check_box(obj)
    rows = [tool_answer(q, lists[q['scene_name']]) for q in questions]
    data = dict(at=now(), model_api_calls=0, reference_values_read=False, model_results_read=False,
                plan_sha256=sha(OUT/'PLAN.md'), rows=rows,
                alignment={task: alignment_summary([r for r in rows if r['question_type'] == task]) for task in TASKS[:2]})
    data['alignment']['distance_and_size'] = alignment_summary([r for r in rows if r['question_type'] in TASKS[:2]])
    write_new(OUT/'tool_answers.json', data)
    write_new(OUT/'tool_answers.sha256', sha(OUT/'tool_answers.json')+'  tool_answers.json\n')
    return data


def hybrid_answer(estimate, model_answer):
    return str(estimate['answer']) if estimate['covered'] else model_answer


def evaluate(rows, version, model, refs, predictions):
    pairs = []
    for row in rows:
        qid, task = row['qid'], row['question_type']
        reference = refs[qid]['ground_truth']
        val = scoring.to_float(reference)
        if val is None or not math.isfinite(val) or val <= 0:
            raise ValueError('Metric target must be positive finite; no rule change permitted')
        pred = predictions[model][qid]
        baseline = scoring.score(pred['answer'], task, reference)
        if not math.isclose(baseline, pred['score'], rel_tol=0, abs_tol=1e-12):
            raise ValueError('Stored and official model score differ')
        e = row['estimates'][version]
        hybrid = hybrid_answer(e, pred['answer'])
        value = scoring.score(hybrid, task, reference)
        pairs.append(dict(qid=qid, scene_id=row['scene_id'], covered=e['covered'], hybrid_answer=hybrid,
                          model_answer=pred['answer'], baseline_mra=baseline, hybrid_mra=value,
                          tool_mra=value if e['covered'] else None, difference=value-baseline))
    covered = [r for r in pairs if r['covered']]
    mean = lambda rows, key: float(np.mean([r[key] for r in rows])) if rows else None
    return dict(n=len(pairs), covered=len(covered), coverage=len(covered)/len(pairs),
                covered_tool_mra=mean(covered, 'tool_mra'), covered_model_mra=mean(covered, 'baseline_mra'),
                covered_comparison=base.paired_ci([r['difference'] for r in covered], [r['scene_id'] for r in covered]),
                hybrid_mra=mean(pairs, 'hybrid_mra'), baseline_mra=mean(pairs, 'baseline_mra'),
                comparison=base.paired_ci([r['difference'] for r in pairs], [r['scene_id'] for r in pairs]), paired_rows=pairs)


def decision(result):
    c = result['comparison']
    return dict(passed=c['difference'] is not None and c['difference'] >= .03 and c['ci95'][0] > 0,
                gain=c['difference'], ci95=c['ci95'], minimum_gain=.03, required_ci_lower='>0')


def analyze(tool, refs, predictions):
    groups = {task: [r for r in tool['rows'] if r['question_type'] == task] for task in TASKS}
    groups['distance_and_size'] = [r for r in tool['rows'] if r['question_type'] in TASKS[:2]]
    comparisons = {group: {v: {model: evaluate(rows, v, model, refs, predictions) for model in MODELS} for v in VERSIONS} for group, rows in groups.items()}
    decisions = {name: decision(comparisons[name]['V_unique']['q36_R_G32']) for name in (*TASKS[:2], 'distance_and_size')}
    return dict(at=now(), comparisons=comparisons, decisions=decisions, alignment=tool['alignment'],
                settings=read(OUT/'freeze.json')['settings'], official_commit=scoring.OFFICIAL_COMMIT,
                tool_answers_sha256=sha(OUT/'tool_answers.json'), model_api_calls=0, cost_cny=0,
                local_protected_reference_or_model_files_read=False,
                public_source_review_limitation='See SOURCE_REVIEW_NOTE.md; automatically returned public examples were not mapped to IDs or used for rules.')


def report(scores):
    f = lambda value: 'NA' if value is None else f'{100*value:.2f}'
    ci = lambda values: 'NA' if values is None else '['+', '.join(f(v) for v in values)+']'
    names = dict(object_abs_distance='距离', object_size_estimation='尺寸', room_size_estimation='面积（仅描述）', distance_and_size='距离+尺寸')
    order = (*TASKS[:2], 'distance_and_size', TASKS[2])
    lines = ['# metric_tool_check_v2', '', '零模型API调用、费用¥0。570题为开发集；距离83题、尺寸108题，合并191题按题等权；面积14题仅描述。',
             'q36为qwen3.6-plus-2026-04-02的原视频基线q36_R_G32，q3为qwen3-vl-plus对应基线。分数0–100，差值单位为分。', '',
             '| 题型 | 版本 | 覆盖/总题（%） | 覆盖工具MRA | 覆盖q36 MRA | 覆盖差值 | 混合MRA | 全题q36 MRA | 混合差值 | 按题95% CI | 场景聚类95% CI |',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|']
    for task in order:
        for v in VERSIONS:
            r = scores['comparisons'][task][v]['q36_R_G32']; c = r['comparison']
            lines.append(f'| {names[task]} | {v} | {r["covered"]}/{r["n"]}（{f(r["coverage"])}） | {f(r["covered_tool_mra"])} | {f(r["covered_model_mra"])} | {f(r["covered_comparison"]["difference"])} | {f(r["hybrid_mra"])} | {f(r["baseline_mra"])} | {f(c["difference"])} | {ci(c["ci95"])} | {ci(c["scene_ci95"])} |')
    lines += ['', '| 题型 | 总题 | 全exact | 需要synonym | 需要headword | 未匹配 | 合并前多实例题 | 合并后多分量题 |',
              '|---|---:|---:|---:|---:|---:|---:|---:|']
    for task in (*TASKS[:2], 'distance_and_size'):
        r = scores['alignment'][task]; c = r['question_exclusive']
        lines.append(f'| {names[task]} | {r["n"]} | {c["exact"]} | {c["synonym"]} | {c["headword"]} | {c["unmatched"]} | {r["multi_before"]} | {r["multi_after"]} |')
    lines += ['', '第二表按全部目标命中后的最晚对齐步骤互斥归类；任一类别缺失归未匹配。多实例/多分量列以全部该任务题统计，可能包括另一类别缺失的题。逐类别次数及非互斥命中题数见scores.json。面积不适用类别对齐，两版本使用同一原始框凸包。', '',
              '## 主判定', '', '仅V_unique相对q36：增益≥3分且按题配对bootstrap 95%CI下限>0才通过。三个结果分别报告；不以合并结果替代单任务。未加多重校正或事后门槛。', '']
    for task, d in scores['decisions'].items():
        lines.append(f'- {names[task]}：**{"通过" if d["passed"] else "不通过"}**；增益{f(d["gain"])}，95%CI {ci(d["ci95"])}。')
    lines += ['', '## q3辅助对照', '', '| 题型 | 版本 | 覆盖工具MRA | 覆盖q3 MRA | 全题混合MRA | 全题q3 MRA | 差值 | 按题95% CI | 场景聚类95% CI |', '|---|---|---:|---:|---:|---:|---:|---|---|']
    for task in order:
        for v in VERSIONS:
            r = scores['comparisons'][task][v]['q3_R_G32'];c = r['comparison']
            lines.append(f'| {names[task]} | {v} | {f(r["covered_tool_mra"])} | {f(r["covered_model_mra"])} | {f(r["hybrid_mra"])} | {f(r["baseline_mra"])} | {f(c["difference"])} | {ci(c["ci95"])} | {ci(c["scene_ci95"])} |')
    lines += ['', '## 覆盖子集的配对不确定性', '', '| 题型 | 版本 | 模型 | 覆盖差值 | 按题95% CI | 场景聚类95% CI |', '|---|---|---|---:|---|---|']
    for task in order:
        for v in VERSIONS:
            for model in MODELS:
                r = scores['comparisons'][task][v][model]['covered_comparison']
                lines.append(f'| {names[task]} | {v} | {model} | {f(r["difference"])} | {ci(r["ci95"])} | {ci(r["scene_ci95"])} |')
    lines += ['', '## 规则与限制', '',
              '覆盖时无条件用工具，未覆盖时使用各模型原答案；未按参考、模型得分或相符程度择优。V_largest只作次要结果，不参与判定。',
              '同义词表包含预先承认的上下位扩展，可能匹配错误物体；近中心或重叠规则可能合并不同真实物体，连通链可能扩张包围框。真实目标唯一不意味着预测实例唯一。',
              '论文附录明确支持尺寸唯一性；绝对距离唯一性仍作为假设。原文短引及来源见PLAN.md。公开检索自动附带示例，未映射其ID；不能保证与保留题完全无重叠，见SOURCE_REVIEW_NOTE.md。',
              '仅开发集结果，不作为确证结论；本地确证集参考和模型结果文件未读取。metric_tool_check_v1的代码、结论和结果均保留原样。',
              'bootstrap为1000次、seed=0；官方MRA及v1几何/聚类bootstrap函数直接复用。原模型无效答案在回退时保留官方评分。',
              'PLAN.sha256和freeze.json固定规则、代码及输入；tool_answers.json在参考和模型结果解析之前锁定。运行与测试日志、失败事件均保留。']
    return '\n'.join(lines)+'\n'


def score():
    verify()
    if (OUT/'scores.json').exists():
        validate()
        return read(OUT/'scores.json')
    if sha(OUT/'tool_answers.json') != (OUT/'tool_answers.sha256').read_text().split()[0]:
        raise ValueError('Tool output changed before scoring')
    tool = read(OUT/'tool_answers.json')
    questions, forbidden = base.load_scope()
    if len(tool['rows']) != 570 or {r['qid'] for r in tool['rows']} != {q['id'] for q in questions}:
        raise ValueError('Tool question scope mismatch')
    if tool['reference_values_read'] or tool['model_results_read']:
        raise ValueError('Tool construction saw answers')
    event('reference_access', allowed_ids=570, protected_ids=len(forbidden), source=str(base.REFERENCES), tool_answers_sha256=sha(OUT/'tool_answers.json'))
    refs = base.load_references(questions, forbidden)
    raw = read(base.MODELS)
    predictions = {}
    for model in MODELS:
        rows = raw[model]
        if len(rows) != 570 or {r['qid'] for r in rows} != {q['id'] for q in questions}:
            raise ValueError('Model scope mismatch')
        predictions[model] = {r['qid']: r for r in rows}
        for q in questions:
            r = predictions[model][q['id']]
            if (r['scene_id'], r['question_type']) != (q['scene_name'], q['question_type']):
                raise ValueError('Model identity mismatch')
    result = analyze(tool, refs, predictions)
    write_new(OUT/'scores.json', result)
    write_new(OUT/'README.md', report(result))
    write_new(OUT/'RESULTS.sha256.json', {name: sha(OUT/name) for name in ('tool_answers.json', 'tool_answers.sha256', 'scores.json', 'README.md')})
    return result


def validate():
    verify()
    for name, h in read(OUT/'RESULTS.sha256.json').items():
        if sha(OUT/name) != h:
            raise ValueError('Changed result: '+name)
    return dict(status='validated', model_api_calls=0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('freeze', 'build', 'score', 'validate'))
    action = p.parse_args().action
    event('start', command=action, model_api_calls=0)
    try:
        with base.offline():
            globals()[action]()
        event('success', command=action, model_api_calls=0)
        print(json.dumps(dict(action=action, status='ok', model_api_calls=0)))
    except Exception as exc:
        event('failure', command=action, error_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
        raise


if __name__ == '__main__':
    main()
