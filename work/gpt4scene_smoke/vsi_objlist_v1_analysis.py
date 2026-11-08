"""Official VSI scoring, only after the run is closed and every attempt is settled."""
from collections import Counter
import math

import vsi_objlist_v1_inputs as i
import vsi_objlist_v1_runtime as r
import vsi_v1_analysis as stats
import vsi_v2_analysis as old
import vsi_v1_scoring as s

OUT = i.OUT
PRIMARY = {'H1a': ('q3', 'R_G32', 'RL', 'stage1'), 'H1b': ('q36', 'R_G32', 'RL', 'stage1'),
           'H2a': ('q3', 'M_N_32', 'ML', 'stage2'), 'H2b': ('q36', 'M_N_32', 'ML', 'stage2')}
DISPLAY = ('R_G32', 'RL', 'M_N_32', 'ML', 'T_0', 'TL')
LABELS = {'RL': 'R+L', 'ML': 'M+L', 'TL': 'T+L'}


def ensure_closed():
    closure = i.read(OUT / 'RUN_CLOSED.json')
    for p, h in closure['record_hashes'].items():
        if i.sha(p) != h:
            raise ValueError('Closed run records changed')
    starts = {p.name for p in (r.PRIVATE / 'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (r.PRIVATE / 'attempts').glob('*.json')}
    if starts != attempts or len(starts) != closure['attempts']:
        raise ValueError('Unsettled or new requests; references remain closed')
    plans = {p: i.load_plan(p, False) for p in ('pilot', 'stage1', 'stage2')}
    expected = {c['cell_id'] for plan in plans.values() for c in plan['cells']}
    actual = {p.stem for p in (r.PRIVATE / 'responses').glob('*.json')}
    if not actual <= expected:
        raise ValueError('Unexpected response')
    for plan in plans.values():
        for c in plan['cells']:
            if r.engine.state(c) in ('unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'):
                raise ValueError('Inconsistent request ledger')
    for p, h in i.read(OUT / 'analysis_manifest.json')['sources'].items():
        if i.sha(p) != h:
            raise ValueError('Analysis source changed')
    return closure, plans


def load_scored():
    closure, plans = ensure_closed()  # Must precede reference or historical-score parsing.
    refs = {row['id']: row for row in old.reference_rows()}
    questions = {row['id']: row for row in i.read(i.LOCAL / 'questions.json')['test']}
    scored, excluded = {}, []
    for model, folder in [('q3', i.v2.OUT), ('q36', i.v3.OUT)]:
        previous = i.read(folder / 'paired_scores.json')
        for condition in ('R_G32', 'M_N_32', 'T_0'):
            rows = previous[condition]
            for row in rows:
                q = questions[row['qid']]
                if (row['scene_id'], row['question_type']) != (q['scene_name'], q['question_type']):
                    raise ValueError('Historical control identity mismatch')
            scored[model + '_' + condition] = {row['qid']: row for row in rows}
    for model in i.MODELS:
        for arm in i.ARMS:
            scored[model + '_' + arm] = {}
    for phase in ('stage1', 'stage2'):
        for cell in plans[phase]['cells']:
            state = r.engine.state(cell)
            if state not in ('ok', 'transport_failure'):
                excluded.append(dict(cell_id=cell['cell_id'], qid=cell['qid'], config=cell['config'], status=state))
                continue
            row = i.read(r.PRIVATE / 'responses' / (cell['cell_id'] + '.json'))
            if row['status'] != 'ok':
                excluded.append(dict(cell_id=cell['cell_id'], qid=cell['qid'], config=cell['config'], status=row['status']))
                continue
            ref = refs[cell['qid']]
            if (ref['dataset'], ref['scene_name'], ref['question_type']) != ('scannet', cell['scene_id'], cell['question_type']):
                raise ValueError('Reference identity mismatch')
            answer = row.get('answer') or ''
            value = s.score(answer, cell['question_type'], ref['ground_truth'])
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError('Scoring range error')
            scored[cell['config']][cell['qid']] = dict(qid=cell['qid'], scene_id=cell['scene_id'],
                question_type=cell['question_type'], task=cell['task'], score=value, answer=answer,
                usage=row.get('usage'), latency_seconds=row.get('latency_seconds'),
                parse_valid=s.parsed_answer(answer, cell['question_type'], questions[cell['qid']]['options']) is not None)
    return scored, excluded, closure, plans


def usage_report():
    attempts = [i.read(p) for p in (r.PRIVATE / 'attempts').glob('*.json')]
    result = dict(ledger=i.read(r.PRIVATE / 'budget_ledger.json'), attempts=len(attempts),
        retries=sum(x['attempt'] > 1 for x in attempts),
        timeouts=sum('Timeout' in x.get('error_type', '') for x in attempts),
        http_status=dict(Counter(str(x.get('http_status')) for x in attempts)), models={})
    for model in i.MODELS:
        subset = [x for x in attempts if x['config'].startswith(model + '_')]
        usages = [x['usage'] for x in subset if x.get('usage')]
        result['models'][model] = dict(attempts=len(subset), retries=sum(x['attempt'] > 1 for x in subset),
            prompt_tokens=sum(x['prompt_tokens'] for x in usages), completion_tokens=sum(x['completion_tokens'] for x in usages),
            known_cny=sum(x['settled_known_microcny'] for x in subset) / 1e6,
            unknown_cny=sum(x['uncertain_reserve_microcny'] for x in subset) / 1e6,
            returned_models=sorted({x['response_json']['model'] for x in subset
                if isinstance(x.get('response_json'), dict) and x['response_json'].get('model')}))
    return result


def comparisons(scored, complete):
    result = {}
    for h, (model, control, arm, phase) in PRIMARY.items():
        row = stats.compare(scored, [(model + '_' + control, model + '_' + arm, 1)], permutations=complete[phase])
        row.update(status='completed' if complete[phase] else '未完成', p_holm=None)
        result[h] = row
    tested = [h for h in PRIMARY if result[h]['status'] == 'completed' and result[h]['p'] is not None]
    for h, pv in zip(tested, stats.holm([result[h]['p'] for h in tested]), strict=True):
        result[h]['p_holm'] = pv
    return result, tested


def analyze():
    scored, excluded, closure, plans = load_scored()
    complete = {p: r.terminal(plans[p]) for p in ('stage1', 'stage2')}
    primary, family = comparisons(scored, complete)
    by_task, by_format, descriptive = {}, {}, {}
    questions = i.read(i.LOCAL / 'questions.json')['test']
    task_by_id = {c['qid']: c['task'] for c in plans['stage1']['cells']}
    for model in i.MODELS:
        terms = [(model + '_R_G32', model + '_RL', 1)]
        by_task[model] = {task: stats.compare(scored, terms, restrict=[q for q, t in task_by_id.items() if t == task], permutations=False)
            for task in sorted(set(task_by_id.values()))}
        by_format[model] = {label: stats.compare(scored, terms, restrict=[q['id'] for q in questions if s.is_mc(q['question_type']) == flag], permutations=False)
            for label, flag in [('mc', True), ('numerical', False)]}
        for name, control, arm in [('list_only', 'T_0', 'TL'), ('images_given_list', 'TL', 'RL')]:
            descriptive[model + '_' + name] = stats.compare(scored, [(model + '_' + control, model + '_' + arm, 1)], permutations=False)
    # Two contrasts with opposite weights yield the difference of the model-specific effects.
    cross = stats.compare(scored, [('q36_R_G32', 'q36_RL', 1), ('q3_R_G32', 'q3_RL', -1)], permutations=False)
    descriptive['cross_model_H1_q36_minus_q3'] = cross
    result = dict(conditions={c: stats.condition_summary(arm) for c, arm in scored.items()},
        primary=primary, holm_family=family, by_task=by_task, by_format=by_format, descriptive=descriptive,
        complete=complete, closure=closure, usage=usage_report(), official_scoring_commit=s.OFFICIAL_COMMIT)
    i.save(OUT / 'scores.json', result)
    i.save(OUT / 'paired_scores.json', {c: list(rows.values()) for c, rows in scored.items()})
    i.save(OUT / 'exclusions.json', dict(cells=excluded,
        rule='Terminal transport failure or unrequested cell excluded only from involving comparisons; invalid parsed answers retain official score.',
        comparisons={k: dict(n=v['n'], paired_ids=v['paired_ids'], status=v['status']) for k, v in primary.items()}))
    report(result, excluded)
    return result


def report(result, excluded):
    fmt, ci = stats.fmt, stats.ci
    lines = ['# vsi_objlist_v1 结果', '',
        '同一批570道正式题、45个场景；10道独立试跑题。分数为0–100，效应单位为百分点。',
        '主指标为逐题平均；官方任务均分另列。对照组复用vsi_v2/vsi_v3，没有重跑。', '',
        '| 模型 | 条件 | n | 逐题均分 | 官方任务均分 | 选择题准确率 | 数值MRA | 平均输入token |',
        '|---|---|---:|---:|---:|---:|---:|---:|']
    for model in i.MODELS:
        for arm in DISPLAY:
            v = result['conditions'][model + '_' + arm]
            tok = 'NA' if v['mean_prompt_tokens'] is None else f'{v["mean_prompt_tokens"]:.1f}'
            lines.append(f'| {i.MODELS[model]["model"]} | {LABELS.get(arm, arm)} | {v["n"]} | {fmt(v["micro_score"])} | {fmt(v["official_macro"]["overall"])} | {fmt(v["mc_accuracy"])} | {fmt(v["na_mra"])} | {tok} |')
    lines += ['', '| 假设 | 状态 | n | 差值 | 95% CI | Holm p | 场景聚类95% CI |', '|---|---|---:|---:|---|---:|---|']
    for h, v in result['primary'].items():
        pv = 'NA' if v['p_holm'] is None else f'{v["p_holm"]:.6f}'
        lines.append(f'| {h} | {v["status"]} | {v["n"]} | {fmt(v["difference"])} | {ci(v["ci95"])} | {pv} | {ci(v["scene_ci95"])} |')
    lines += ['', 'H1a/H2a为qwen3-vl-plus，H1b/H2b为qwen3.6-plus；H1是R+L−R_G32，H2是M+L−M_N_32。',
        'Holm实际检验族：' + ', '.join(result['holm_family']) + '。未完成假设不作确证判定。', '',
        '| 模型 | 任务/题型 | n | H1差值 | 95% CI |', '|---|---|---:|---:|---|']
    for model in i.MODELS:
        for name, v in {**result['by_task'][model], **result['by_format'][model]}.items():
            lines.append(f'| {model} | {name} | {v["n"]} | {fmt(v["difference"])} | {ci(v["ci95"])} |')
    lines += ['', '| 描述性比较 | n | 差值 | 95% CI |', '|---|---:|---:|---|']
    for name, v in result['descriptive'].items():
        lines.append(f'| {name} | {v["n"]} | {fmt(v["difference"])} | {ci(v["ci95"])} |')
    usage, ledger = result['usage'], result['usage']['ledger']
    lines += ['', 'list_only为T+L−T_0；images_given_list为R+L−T+L；跨模型差为q36的H1减q3的H1。描述性项目不作p值判定。', '',
        f'新请求{usage["attempts"]}次，重试{usage["retries"]}次，超时{usage["timeouts"]}次。',
        f'已知usage估价¥{ledger["known_settled_cny"]:.6f}，未知预留¥{ledger["uncertain_reserve_cny"]:.6f}，预算占用¥{ledger["budget_exposure_cny"]:.6f}/¥38。估价不等于控制台扣费。',
        f'正式格未完成或链路失败共{len(excluded)}格；逐比较配对剔除，格式无效答案保留官方评分。',
        '模型与token/费用分项见scores.json。清单构建及token估计见LISTS.md，试跑门槛见PILOT.md。', '',
        '局限：对照组在更早时间运行；Mask3D可能误检、漏检或错误定位；清单不含墙和地板，房间面积只能间接推断。',
        '场景沿用vsi_v2；结果不代表新场景泛化。文本中坐标说明继承objlist_v1，未用ScanNet真值校正。']
    i.text(OUT / 'README.md', '\n'.join(lines) + '\n')


if __name__ == '__main__':
    analyze()
