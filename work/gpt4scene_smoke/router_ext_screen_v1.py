"""Zero-call development screening of Mask3D and multi-view router extensions."""
import argparse
from collections import Counter
from itertools import product
import json
import math
import os
from pathlib import Path
import re
from statistics import mean, median
import sys
import tempfile
import traceback
from datetime import datetime, timezone

import metric_tool_check_v1 as base
import metric_tool_check_v2 as matching
import vsi_v1_scoring as official


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/router_ext_screen_v1'
PLAN_HASH = 'c66c57ba524e6470adf3932c4dce9390ad3e003f5ff883e33b6a2937369565c5'
MATCH_FREEZE_HASH = '83774d6f0b3adcb904c97e0994fc5453b15829b88d67f845e43bd1d6074af81a'
OLD = ROOT / 'results/metric_tool_check_v2'
FRAMES = ROOT / 'results/vsi_reason_pilot_v1/paired_scores.json'
FRAME_HASHES = FRAMES.with_name('RESULTS.sha256.json')
MODELS = ('q3', 'q36')
REL, SIZE, COUNT, DIST, ROOM = (
    'object_rel_distance', 'object_size_estimation', 'object_counting',
    'object_abs_distance', 'room_size_estimation',
)
DIRECTIONS = tuple('object_rel_direction_' + level for level in ('easy', 'medium', 'hard'))
NUMERIC = (DIST, SIZE, ROOM, COUNT)
GROUPS = {
    REL: ('A_unique', 'A_consensus', 'A_min'),
    **{name: ('B_unique', 'B_consensus') for name in DIRECTIONS},
    SIZE: ('C1', 'C2', 'C3', 'E'), COUNT: ('D1', 'D2', 'D3', 'E'),
    DIST: ('E',), ROOM: ('E',),
}
COUNTS = {REL: 61, DIRECTIONS[0]: 0, DIRECTIONS[1]: 64, DIRECTIONS[2]: 50,
          SIZE: 108, COUNT: 60, DIST: 83, ROOM: 14}
DIRECTION_CHOICES = (('left', 'right'), ('left', 'right', 'back'),
                     ('front-left', 'front-right', 'back-left', 'back-right'))
EPS = 1e-12
read, sha = base.read, base.sha


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, value):
    """Create a complete file atomically. On replay only byte-identical output is accepted."""
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    data = text.encode()
    if path.exists():
        require(path.read_bytes() == data, f'Existing output differs: {path.name}')
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.link(temp.name, path)
    finally:
        Path(temp.name).unlink()


def expected_source(sources, path):
    suffix = '/' + str(path.relative_to(ROOT))
    valid = [v for name, v in sources.items() if name.endswith(suffix)]
    require(len(valid) == 1, f'Missing or ambiguous upstream hash for {suffix}')
    return valid[0]


def snapshot():
    require(sha(OUT / 'PLAN.md') == PLAN_HASH and
            (OUT / 'PLAN.sha256').read_text().split() == [PLAN_HASH, 'PLAN.md'],
            'Frozen screening plan changed')
    require(sha(OLD / 'freeze.json') == MATCH_FREEZE_HASH, 'Upstream freeze changed')
    old = read(OLD / 'freeze.json')
    require(matching.SYNONYMS == old['settings']['synonyms'], 'Frozen synonym table changed')
    inherited = [ROOT / name for name in ('metric_tool_check_v2.py', 'metric_tool_check_v1.py',
                 'spatial_scoring.py', 'run.py', 'vsi_v1_scoring.py')]
    inherited += [OLD / 'PLAN.md', base.QUESTIONS, base.SELECTION, base.OBJECTS, base.MODELS]
    sources = {}
    for path in inherited:
        digest = sha(path)
        require(digest == expected_source(old['sources'], path), f'Frozen source changed: {path.name}')
        sources[str(path.relative_to(ROOT))] = digest
    for path in (Path(__file__), ROOT / 'test_router_ext_screen_v1.py', OUT / 'PLAN.md',
                 OUT / 'DEV_SET_DECLARATION.md', OLD / 'freeze.json', FRAMES, FRAME_HASHES):
        sources[str(path.relative_to(ROOT))] = sha(path)
    require(sources[str(FRAMES.relative_to(ROOT))] == read(FRAME_HASHES)[FRAMES.name],
            'Uniform-frame prediction file changed')
    return dict(sources=sources, reference_file=str(base.REFERENCES.relative_to(ROOT)),
                reference_expected_sha256=expected_source(old['sources'], base.REFERENCES),
                baseline_groups=[m + '_R_G32' for m in MODELS], additional_q36_groups=['U32', 'U64'],
                scope='vsi_v2/splits.test', plan_git_commit='4f37198d8c5bf99bbdd40a7056dd1d16789565db',
                official_scoring_commit=official.OFFICIAL_COMMIT, bootstrap_reps=1000, seed=0)


def questions():
    selection = read(base.SELECTION)
    require(sha(base.QUESTIONS) == selection['answer_free_questions_sha256'], 'Question digest mismatch')
    rows = read(base.QUESTIONS)['test']
    ids = {r['id']: (r['scene_id'], r['question_type']) for r in selection['splits']['test']}
    require(len(rows) == len(selection['splits']['test']) == len(ids) == 570, 'Unexpected development size')
    require({q['id']: (q['scene_name'], q['question_type']) for q in rows} == ids,
            'Question identity mismatch')
    require(all(q['dataset'] == 'scannet' and 'ground_truth' not in q for q in rows),
            'Unexpected data in question projection')
    counts = Counter(q['question_type'] for q in rows)
    require(all(counts[k] == n for k, n in COUNTS.items()), 'Task counts changed')
    return sorted(rows, key=lambda q: q['id'])


def option_letters(options):
    letters = {}
    for option in options or []:
        match = re.fullmatch(r'([a-z])\.\s+(.+)', base.normalize(option))
        if not match:
            return {}
        letter, label = match.groups()
        if label in letters or letter.upper() in letters.values():
            return {}
        letters[label] = letter.upper()
    return letters


def parse_template(task, question, options=None):
    """Return categories in role order and an option-text → actual letter mapping."""
    text = base.normalize(question)
    letters = option_letters(options)
    if task == REL:
        pattern = r'measuring from the closest point of each object, which of these objects \(([^)]+)\) is the closest to the (.+?)\?'
        match = re.fullmatch(pattern, text)
        if match:
            choices = [v.strip() for v in match[1].split(',')]
            if len(choices) == len(letters) and set(choices) == set(letters):
                return [match[2], *choices], letters
    elif task in DIRECTIONS:
        pattern = r'if i am standing by the (.+?) and facing the (.+?), is the (.+?) to (.+?)\?'
        match = re.fullmatch(pattern, text.partition('?')[0] + '?')
        if match and set(letters) == set(DIRECTION_CHOICES[DIRECTIONS.index(task)]):
            endings = {
                DIRECTIONS[0]: {f'the left or the right of the {match[2]}', 'my left or right', 'my left or my right'},
                DIRECTIONS[1]: {'my left, right, or back'},
                DIRECTIONS[2]: {'my front-left, front-right, back-left, or back-right'},
            }
            if match[4] in endings[task]:
                return list(match.groups()[:3]), letters
    elif task == SIZE:
        names = base.parse_question(question, task)
        if names:
            return names, {}
    elif task == COUNT:
        match = re.fullmatch(r'how many (.+?)(?:\(s\))? are in this room\?', text)
        if match:
            return [match[1]], {}
    return [], {}


def direction(a, b, c, task):
    """Horizontal ScanNet centers, local forward B−A and local left z×forward."""
    fx, fy = b[0] - a[0], b[1] - a[1]
    vx, vy = c[0] - a[0], c[1] - a[1]
    f, v = math.hypot(fx, fy), math.hypot(vx, vy)
    if min(f, v) <= EPS:
        return None
    cross = (fx * vy - fy * vx) / (f * v)
    dot = (fx * vx + fy * vy) / (f * v)
    if task == DIRECTIONS[1] and math.atan2(abs(cross), dot) >= 3 * math.pi / 4 - EPS:
        return 'back'
    if abs(cross) <= EPS:
        return None
    lateral = 'left' if cross > 0 else 'right'
    if task in DIRECTIONS[:2]:
        return lateral
    require(task == DIRECTIONS[2], 'Unknown direction level')
    if abs(dot) <= EPS:
        return None
    return ('front-' if dot > 0 else 'back-') + lateral


def nearest(distances, letters):
    best = min(distances)
    winners = [letter for d, letter in zip(distances, letters, strict=True) if d - best <= EPS]
    return winners[0] if len(winners) == 1 else None


def votes_for(pools, vote):
    counts = Counter(vote(indices) for indices in product(*(range(len(pool)) for pool in pools)))
    unresolved = counts.pop(None, 0)
    total = sum(counts.values()) + unresolved
    return dict(combinations=total, winners=dict(sorted(counts.items())), unresolved=unresolved,
                unanimous=next(iter(counts)) if total and not unresolved and len(counts) == 1 else None)


def choice_evidence(task, names, records, lookup):
    pools = [r['components'] for r in records]
    if not names or not all(pools):
        return dict(combinations=0, winners={}, unresolved=0, unanimous=None, minimum=None,
                    unique=False, reason='unparsed_template' if not names else 'missing_category')
    if task == REL:
        letters = [lookup[k] for k in names[1:]]
        grids = [[[base.box_distance(a, b) for b in pool] for a in pools[0]] for pool in pools[1:]]
        def vote(indices):
            return nearest([grid[indices[0]][j] for grid, j in zip(grids, indices[1:], strict=True)], letters)
        smallest = [min(min(row) for row in grid) for grid in grids]
        evidence = dict(minimum=nearest(smallest, letters), minimum_distance_by_letter=dict(zip(letters, smallest)))
    else:
        def vote(indices):
            centers = [pool[j]['center'] for pool, j in zip(pools, indices, strict=True)]
            return lookup.get(direction(*centers, task))
        evidence = dict(minimum=None)
    return dict(**evidence, **votes_for(pools, vote), unique=all(len(p) == 1 for p in pools), reason='matched')


def choice_method(evidence, method):
    reason = evidence['reason']
    if reason != 'matched':
        return None, reason
    if method.endswith('_unique') and not evidence['unique']:
        return None, 'multiple_components'
    if method == 'A_min':
        return evidence['minimum'], 'minimum' if evidence['minimum'] else 'tied_minimum'
    if evidence['unanimous'] is not None:
        return evidence['unanimous'], 'unique' if method.endswith('_unique') else 'unanimous'
    return None, 'unresolved_combination' if evidence['unresolved'] else 'disagreeing_combinations'


def pick(raw, tool, use, reason, combined=None):
    return dict(covered=use, reason=reason, tool_candidate=tool,
                answer=str(tool if combined is None else combined) if use else raw)


def size_methods(raw, components):
    p = official.parsed_answer(raw, SIZE)
    lengths = [100 * max(c['size']) for c in components]
    good = [(n, i) for i, n in enumerate(lengths) if n > 0 and math.isfinite(n)]
    candidate, component_id = None, None
    if good and p is not None and p > 0:
        errors = [abs(math.log(n) - math.log(p)) for n, _ in good]
        smallest = min(errors)
        candidate, which = next(pair for pair, e in zip(good, errors, strict=True) if e - smallest <= EPS)
        component_id = components[which]['component_id']
    accepted = candidate is not None and .5 <= candidate / p <= 2
    fail = 'no_positive_size_candidate' if not good else 'invalid_model_estimate'
    reason = 'within_factor_two' if accepted else (fail if candidate is None else 'outside_factor_two')
    ret = dict(C1=pick(raw, candidate, candidate is not None, 'nearest_log' if candidate is not None else fail),
               C2=pick(raw, candidate, accepted, reason),
               C3=pick(raw, candidate, accepted, reason, math.sqrt(candidate) * math.sqrt(p) if accepted else None))
    for result in ret.values():
        result['selected_component'] = component_id
    return ret


def counting_methods(raw, n):
    p = official.parsed_answer(raw, COUNT)
    valid = p is not None and p >= 0
    close = n is not None and valid and abs(n - p) <= 1
    reason = 'unparsed_template' if n is None else 'invalid_model_estimate'
    comparable = n is not None and valid
    lower = n if comparable and n <= p else raw
    return dict(D1=pick(raw, n, n is not None, 'component_count' if n is not None else reason),
                D2=pick(raw, n, close, 'within_one' if close else ('outside_one' if comparable else reason)),
                D3=pick(raw, n, comparable, ('tool_minimum' if n <= p else 'model_minimum')
                        if comparable else reason, lower))


def median_method(raw, task, frames):
    values = [official.parsed_answer(raw, task)]
    values += [official.parsed_answer(frames[c]['answer'], task) if frames[c]['status'] == 'ok' else None
               for c in ('U32', 'U64')]
    use = None not in values
    return pick(raw, median(values) if use else None, use,
                'three_valid_estimates' if use else 'missing_or_unparseable_input')


def index_rows(rows, expected, id_key='qid'):
    index = {row[id_key]: row for row in rows}
    require(len(index) == len(rows) == len(expected) and set(index) == set(expected),
            'Missing, extra or duplicate prediction ID')
    for qid, row in index.items():
        q = expected[qid]
        require((row['scene_id'], row['question_type']) == (q['scene_name'], q['question_type']),
                f'Wrong scene or task for {qid}')
    return index


def model_inputs(qs):
    expected = {q['id']: q for q in qs}
    source = read(base.MODELS)
    raw = {}
    for m in MODELS:
        records = index_rows(source[m + '_R_G32'], expected)
        raw[m] = {qid: row['answer'] for qid, row in records.items()}
        require(all(isinstance(v, str) for v in raw[m].values()), 'Malformed R_G32 raw answer')
    numeric = {qid: q for qid, q in expected.items() if q['question_type'] in NUMERIC}
    require(len(numeric) == 265, 'Wrong three-frame cohort')
    records = index_rows(read(FRAMES), numeric)
    frames = {}
    for qid, item in records.items():
        pair = {c: {k: item['conditions'][c][k] for k in ('status', 'answer')} for c in ('U32', 'U64')}
        require(all(isinstance(v['answer'], str) and isinstance(v['status'], str) for v in pair.values()),
                'Malformed uniform-frame raw answer')
        frames[qid] = pair
    return raw, frames


def predict(qs, lists, baselines, frames):
    category_cache = {}
    rows = []
    for q in qs:
        task, scene, qid = q['question_type'], q['scene_name'], q['id']
        row = dict(qid=qid, scene_id=scene, question_type=task, models={})
        rows.append(row)
        if task not in GROUPS:
            row['scope'] = 'outside_screened_tasks'
            continue
        row['scope'] = 'screened'
        names, letters = parse_template(task, q['question'], q['options'])
        records = []
        for name in names:
            key = scene, name
            if key not in category_cache:
                category_cache[key] = matching.category_record(name, lists[scene])
            records.append(category_cache[key])
        row['roles'] = [dict(category=r['category'], alignment=r['alignment'],
                             matched_instance_ids=r['matched_instance_ids'],
                             components=[c['component_id'] for c in r['components']]) for r in records]
        pools = records[0]['components'] if records else []
        if task == SIZE:
            row['size_candidates_cm'] = {c['component_id']: 100 * max(c['size']) for c in pools}
        if task == COUNT:
            row['tool_count'] = len(pools) if names else None
        if task == REL or task in DIRECTIONS:
            row['option_letters'] = letters
            row['geometry'] = choice_evidence(task, names, records, letters)
        for m in MODELS:
            methods = {}
            raw = baselines[m][qid]
            if task == REL or task in DIRECTIONS:
                for method in GROUPS[task]:
                    letter, reason = choice_method(row['geometry'], method)
                    methods[method] = pick(raw, letter, letter is not None, reason)
            elif task == SIZE:
                methods.update(size_methods(raw, pools))
            elif task == COUNT:
                methods.update(counting_methods(raw, row['tool_count']))
            if m == 'q36' and task in NUMERIC:
                row['uniform_frame_inputs'] = frames[qid]
                methods['E'] = median_method(raw, task, frames[qid])
            if methods:
                row['models'][m] = dict(baseline=raw, methods=methods)
    return rows


def freeze():
    spec = snapshot()
    qs = questions()
    spec['development_ids'] = [q['id'] for q in qs]
    spec['eligible_ids'] = [q['id'] for q in qs if q['question_type'] in GROUPS]
    sealed(OUT / 'freeze.json', spec)
    sealed(OUT / 'freeze.sha256', sha(OUT / 'freeze.json') + '  freeze.json\n')


def verified():
    digest = sha(OUT / 'freeze.json')
    require((OUT / 'freeze.sha256').read_text().split() == [digest, 'freeze.json'], 'Freeze hash differs')
    spec = read(OUT / 'freeze.json')
    require(all(spec.get(k) == v for k, v in snapshot().items()), 'Frozen inputs or code changed')
    qs = questions()
    require([q['id'] for q in qs] == spec['development_ids'] and
            [q['id'] for q in qs if q['question_type'] in GROUPS] == spec['eligible_ids'],
            'Development allowlist changed')
    return qs


def prepare():
    qs = verified()
    raw, frames = model_inputs(qs)
    lists = read(base.OBJECTS)['lists']
    rows = predict(qs, lists, raw, frames)
    sealed(OUT / 'predictions.json', rows)
    sealed(OUT / 'predictions.sha256', sha(OUT / 'predictions.json') + '  predictions.json\n')
    return rows


def reference_projection(qs):
    """Read only eligible records of the authorized dev split, and only these fields."""
    import pyarrow.parquet as pq
    expected = {q['id']: q for q in qs if q['question_type'] in GROUPS}
    require(sorted(expected) == read(OUT / 'freeze.json')['eligible_ids'], 'Unapproved reference ID')
    with base.REFERENCES.open('rb') as stream:
        table = pq.read_table(stream, columns=['id', 'dataset', 'scene_name', 'question_type', 'ground_truth'],
                              filters=[('dataset', '=', 'scannet'), ('id', 'in', sorted(expected))])
    result = {}
    for row in table.to_pylist():
        q = expected[row['id']]
        require(row['id'] not in result and row['dataset'] == q['dataset'] and
                (row['scene_name'], row['question_type']) == (q['scene_name'], q['question_type']),
                'Reference identity mismatch')
        result[q['id']] = row['ground_truth']
    require(result.keys() == expected.keys(), 'Incomplete development reference projection')
    return result


def score_predictions(rows, refs):
    out = []
    for row in rows:
        record = {k: row[k] for k in ('qid', 'scene_id', 'question_type', 'scope')}
        record['models'] = {}
        out.append(record)
        if row['scope'] != 'screened':
            continue
        task, truth = row['question_type'], refs[row['qid']]
        for m, v in row['models'].items():
            baseline = official.score(v['baseline'], task, truth)
            methods = {}
            for name, item in v['methods'].items():
                applied = official.score(item['answer'], task, truth)
                candidate = official.score(str(item['tool_candidate']), task, truth) if item['covered'] else None
                require(0 <= applied <= 1 and 0 <= baseline <= 1 and
                        (candidate is None or 0 <= candidate <= 1), 'Invalid official score')
                if not item['covered']:
                    require(item['answer'] == v['baseline'] and applied == baseline, 'Fallback changed the score')
                methods[name] = dict(score=applied, tool_score_on_covered=candidate,
                                     covered=item['covered'], reason=item['reason'])
            record['models'][m] = dict(baseline_score=baseline, methods=methods)
    return out


def summarize(rows, tasks, name, model, method, screen):
    data = []
    for row in rows:
        if row['question_type'] in tasks:
            v = row['models'][model]
            data.append((row, v['baseline_score'], v['methods'][method]))
    # Both official metrics are exact multiples of a tenth. Resample the same
    # differences in tenths so a mathematically zero CI boundary stays zero.
    ticks = []
    for _, baseline, item in data:
        left, right = 10 * item['score'], 10 * baseline
        require(abs(left - round(left)) <= EPS and abs(right - round(right)) <= EPS,
                'Score outside the official tenths scale')
        ticks.append(round(left) - round(right))
    comparison = base.paired_ci(ticks, [r['scene_id'] for r, _, _ in data], reps=1000)
    def scale_interval(key):
        return [v / 10 for v in comparison[key]] if data else None
    c = [(b, it) for _, b, it in data if it['covered']]
    n = len(data)
    passes = None
    if n and screen:
        passes = 10 * sum(ticks) >= 3 * n and comparison['ci95'][0] > 0
    return dict(task=name, model=model, method=method, screening=screen, n=n, scenes=comparison['scenes'],
                baseline=mean(b for _, b, _ in data) if n else None,
                score=mean(it['score'] for _, _, it in data) if n else None,
                gain=comparison['difference'] / 10 if n else None, question_ci95=scale_interval('ci95'),
                scene_ci95=scale_interval('scene_ci95'),
                covered=len(c), coverage=len(c) / n if n else None,
                covered_method=mean(it['score'] for _, it in c) if c else None,
                covered_tool=mean(it['tool_score_on_covered'] for _, it in c) if c else None,
                covered_baseline=mean(b for b, _ in c) if c else None,
                reasons=dict(sorted(Counter(it['reason'] for _, _, it in data).items())), passes=passes)


def all_summaries(scored):
    primary = []
    for task, methods in GROUPS.items():
        for method in methods:
            for model in (('q36',) if method == 'E' else MODELS):
                primary.append(summarize(scored, (task,), task, model, method, True))
    pooled = [summarize(scored, DIRECTIONS, 'all_directions', m, b, False)
              for b in GROUPS[DIRECTIONS[0]] for m in MODELS]
    pooled.append(summarize(scored, NUMERIC, 'all_four_numeric', 'q36', 'E', False))
    return primary, pooled


LABELS = {REL: '相对距离', **dict(zip(DIRECTIONS, ('方向·简单', '方向·中等', '方向·难'))),
          SIZE: '物体尺寸', DIST: '绝对距离', ROOM: '房间面积', COUNT: '物体计数',
          'all_directions': '方向合计', 'all_four_numeric': '四类数值合计'}


def points(x):
    return '—' if x is None else f'{100*x:.2f}'


def interval(pair):
    return '—' if pair is None else f'[{100*pair[0]:+.2f}, {100*pair[1]:+.2f}]'


def table(rows):
    header = '| 题型 | 方法 | 模型 | 题数 | 基线 | 方法得分 | 差值 | 按题 95% CI | 按场景 95% CI | 覆盖题数（%） | 覆盖内 方法 / 工具 / 基线 | 筛选 |'
    lines = [header, '|---|---|---|---:|---:|---:|---:|---|---|---:|---|---|']
    for r in rows:
        verdict = ('无题' if not r['n'] else '描述') if r['passes'] is None else ('带去确证' if r['passes'] else '未通过')
        change = '—' if r['gain'] is None else f"{100*r['gain']:+.2f}"
        coverage = f"{r['covered']}（{100*r['coverage']:.1f}%）" if r['coverage'] is not None else '—'
        on = ' / '.join(points(r[k]) for k in ('covered_method', 'covered_tool', 'covered_baseline'))
        fields = [LABELS[r['task']], r['method'], r['model'], str(r['n']), points(r['baseline']),
                  points(r['score']), change, interval(r['question_ci95']), interval(r['scene_ci95']),
                  coverage, on, verdict]
        lines.append('| ' + ' | '.join(fields) + ' |')
    return lines


def readme(scores):
    primary, pooled, audit = scores['screen'], scores['descriptive'], scores['audit']
    winners = [f"{r['model']} {LABELS[r['task']]} {r['method']}（{100*r['gain']:+.2f} 分）"
               for r in primary if r['passes']]
    lines = ['# 路由器扩展组件的开发集筛选', '', '## 分题型筛选结果', '',
             f"达到预定门槛的 {len(winners)}/{sum(r['passes'] is not None for r in primary)} 项"
             + ('为' + '、'.join(winners) + '。' if winners else '。'),
             'q3 为 qwen3-vl-plus，q36 为 qwen3.6-plus-2026-04-02。以各自 R_G32 为基线。'
             '相对距离和方向用选择题准确率，其余用数值 MRA，均以 0–100 分呈现。', '',
             *table(primary), '',
             '分母含全部回退题。覆盖内三项依次为方法得分、原工具候选得分和同批基线得分。'
             'C3 的原候选为所选框最长边，D3 为分量数，E 为三套答案的中位数。', '',
             '门槛为全题增益至少 3 分且按题区间下限严格大于 0，以未舍入数值判定。'
             '两种区间均用 1000 次配对 bootstrap，seed 0。场景聚类区间用完整扫描 ID 重采样。'
             '各项分别筛选，未做多重校正；这些结果仅供选择下一轮确证组件。', '',
             '## 预定的合并描述', '', *table(pooled), '',
             '## 范围与复算', '',
             f"570 道开发题来自 {audit['development_scenes']} 个场景。{audit['reference_rows']} 道进入至少一种方法的评估，"
             f"另 {570-audit['reference_rows']} 道仅登记题号与题型。E 使用四类数值题共 265 道。"
             '方向简单题在本开发集中为 0 道。', '',
             f"计数模板中，有 {audit['count_zero_matches']} 道题的类别匹配到 0 个预测分量，按计划工具数为 0。"
             f"E 有 {audit['median_fallbacks']} 道缺少三个可用数值而回退。"
             '每个回退原因、候选分量、组合投票数及原答案均在逐题记录中。', '',
             '模型 API 调用 0 次，新增费用 ¥0。预测先写入 predictions.json 并封存 SHA256，评分时仅按开发题 ID 提取参考。'
             '原有留出实验的答案和结果未被读取。', '',
             '复算依次执行下列命令。解释器需安装仓库已有的 NumPy、PyArrow 及上游模块依赖。', '',
             '~~~sh', 'python -m pytest -q test_router_ext_screen_v1.py',
             'python router_ext_screen_v1.py freeze', 'python router_ext_screen_v1.py prepare',
             'python router_ext_screen_v1.py score', '~~~', '',
             'PLAN.sha256 与 freeze.json 记录规则和输入；predictions.json 保存评分前的全部方法输出，'
             'paired_scores.json 以相同题号保存官方得分，scores.json 保存未舍入的配对统计。', '']
    return '\n'.join(lines)


def score():
    qs = verified()
    pred_path = OUT / 'predictions.json'
    require((OUT / 'predictions.sha256').read_text().split() == [sha(pred_path), pred_path.name],
            'Prediction seal mismatch')
    predictions = read(pred_path)
    require([(r['qid'], r['scene_id'], r['question_type']) for r in predictions] ==
            [(q['id'], q['scene_name'], q['question_type']) for q in qs], 'Prediction identity mismatch')
    refs = reference_projection(qs)
    scored = score_predictions(predictions, refs)
    primary, pooled = all_summaries(scored)
    scores = dict(units='0..1 in JSON; differences and scores ×100 in README', development_only=True,
                  official_scorer_commit=official.OFFICIAL_COMMIT, bootstrap_reps=1000, seed=0,
                  audit=dict(development_n=len(qs), development_scenes=len({q['scene_name'] for q in qs}),
                             reference_rows=len(refs), count_zero_matches=sum(r.get('tool_count') == 0 for r in predictions),
                             median_fallbacks=sum(r['n'] - r['covered'] for r in primary if r['method'] == 'E'),
                             model_api_calls=0, cost_cny=0, freeze_sha256=sha(OUT / 'freeze.json'),
                             predictions_sha256=sha(pred_path)), screen=primary, descriptive=pooled)
    sealed(OUT / 'paired_scores.json', scored)
    sealed(OUT / 'scores.json', scores)
    sealed(OUT / 'README.md', readme(scores))
    names = ('freeze.json', 'predictions.json', 'paired_scores.json', 'scores.json', 'README.md')
    sealed(OUT / 'RESULTS.sha256.json', {name: sha(OUT / name) for name in names})


def install_io_boundary(action):
    # Deny protected datasets and every unlisted experiment result even if a helper changes.
    results = ROOT / 'results'
    allowed = {base.SELECTION, base.QUESTIONS, base.OBJECTS, base.MODELS, FRAMES,
               FRAME_HASHES, OLD / 'PLAN.md', OLD / 'freeze.json'}
    if action == 'score':
        allowed.add(base.REFERENCES)
    runtime = Path(sys.prefix).resolve()
    def guard(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo'):
            raise PermissionError('Offline experiment: network disabled')
        if event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):
            p = Path(os.fsdecode(args[0])).resolve()
            if p.is_relative_to(results) and not (
                p in allowed or p.is_relative_to(OUT) or p.is_relative_to(runtime)
            ):
                raise PermissionError(f'Experiment data path outside approved scope: {p.name}')
    sys.addaudithook(guard)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('freeze', 'prepare', 'score'))
    action = parser.parse_args().action
    install_io_boundary(action)
    try:
        with base.offline():
            {'freeze': freeze, 'prepare': prepare, 'score': score}[action]()
    except Exception:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        sealed(OUT / 'events' / f'{stamp}_{action}_failure.txt', traceback.format_exc())
        raise
    print(f'{action}: ok')


if __name__ == '__main__':
    main()
