"""Revision five descriptive analyses from sealed observations and existing primary scores."""
from collections import defaultdict

import gpt4o_vsi_v1_rate_run as previous


flow = previous.flow
science = previous.science
REVISION = 'revision_5'


def response_category(base, protocol):
    if base['status'] != 'ok':
        return 'transport_failure'
    if base['refused']:
        return 'refusal'
    if base['parsed'][protocol] is None:
        return 'other_unparseable'
    return 'answered'


def paired_effect(rows):
    pairs = sorted((r for r in rows if {'R', 'route'} <= r['scores'].keys()), key=lambda r: r['qid'])
    deltas = [r['scores']['route'] - r['scores']['R'] for r in pairs]
    effect = science.inference(deltas, [r['scene_id'] for r in pairs], permutations=False)
    return dict(eligible=len(rows), paired_ids=[r['qid'] for r in pairs],
                **{key: effect[key] for key in ('n', 'difference', 'ci95', 'scene_ci95')})


def supplement(scored, observations, enabled, protocol):
    """Take the exact paired scores used for the primary analysis, including zero-scored refusals."""
    bases = {(key, qid): arms['R'] for (key, qid), arms in science.group_questions(observations).items()}
    subsets = defaultdict(list)
    seen = set()
    for row in scored:
        group = row['group']
        key = (f'h{group}', row['qid'])
        base = bases[key]
        if (key in seen or group not in (1, 2) or row['question_type'] not in science.TASKS
                or (row['question_type'], row['scene_id']) != (base['question_type'], base['scene_id'])):
            raise ValueError('Supplemental score and observation identities differ')
        seen.add(key)
        subsets[group].append(dict(row, baseline_status=response_category(base, protocol)))
    if seen != {key for key, value in bases.items() if value['question_type'] in science.TASKS}:
        raise ValueError('Incomplete set of held-out metric scores')

    conditional, four_cells, outside = [], [], []
    for group in (1, 2):
        rows = subsets[group]
        for h, task in science.confirm_v1.TASKS.items():
            if h == 'H4' and not enabled:
                continue
            scope = [r for r in rows if task is None or r['question_type'] == task]
            answered = [r for r in scope if r['baseline_status'] == 'answered']
            conditional.append(dict(group=group, hypothesis=h, planned=len(scope), **paired_effect(answered)))

        distance = [r for r in rows if r['question_type'] == science.router.DIST]
        excluded = defaultdict(list)
        cells = defaultdict(list)
        for r in distance:
            status, mode = r['baseline_status'], r['mode']
            if status not in ('answered', 'refusal'):
                excluded[status].append(r['qid'])
            elif mode not in ('unique', 'multiple'):
                excluded['unmatched_or_rejected_candidate'].append(r['qid'])
            elif not {'R','route'} <= r['scores'].keys():
                excluded['incomplete_pair'].append(r['qid'])
            else:
                cells[status, mode].append(r)
        for status in ('answered', 'refusal'):
            for mode in ('unique', 'multiple'):
                members = sorted(cells[status, mode], key=lambda r: r['qid'])
                gain = sum(r['scores']['route'] - r['scores']['R'] for r in members)
                n = len(members)
                four_cells.append(dict(group=group, baseline_status=status, mode=mode, n=n,
                                       difference=gain/n if n else None, paired_ids=[r['qid'] for r in members]))
        outside.append(dict(group=group, planned=len(distance),
                            excluded={k:sorted(v) for k,v in sorted(excluded.items())}))
    return dict(protocol=protocol, size_list_enabled=enabled, conditional=conditional,
                distance=four_cells, distance_exclusions=outside)


def append_supplement_a(lines, scores_a, seal_a):
    protocol = scores_a['protocol']
    if seal_a['protocol'] != protocol or seal_a['stage'] != 'A':
        raise ValueError('Supplement requires the same sealed A observations as the primary analysis')
    detail = supplement(scores_a['by_parser'][protocol]['per_question'], seal_a['rows'],
                        scores_a['calibration']['enable_size_list'], protocol)
    detail['prediction_sha256'] = scores_a['prediction_sha256']
    flow.save(f'{REVISION}/supplement_A.json', detail)
    lines.extend(['', '### 预登记的补充分析', '',
                  '以下按主解析器筛选看图基线有可解析回答的题。沿用相应假设的配对要求；'
                  '有可解析基线但附清单回答拒答的题仍按零分参与配对。差值以百分制分数表示，'
                  '区间分别按题和场景重采样 1,000 次（种子 0）。仅报告估计及区间。'])
    science.table(lines, ['批次','对比','原题数','基线可解析','可配对','路由器减基线','题级 95% CI','场景 95% CI'],
                  [[r['group'],r['hypothesis'],r['planned'],r['eligible'],r['n'],science.points(r['difference']),
                    science.ci(r['ci95']),science.ci(r['scene_ci95'])] for r in detail['conditional']])
    if not detail['size_list_enabled']:
        lines.extend(['', '开发校准停用了尺寸清单，按预注册未设 H4。'])
    status_names = {'answered': '已作答（可解析）', 'refusal': '拒答'}
    mode_names = {'unique': '唯一', 'multiple': '多个'}
    science.table(lines, ['批次','距离题看图基线','几何候选','配对题数','路由器减基线'],
                  [[r['group'],status_names[r['baseline_status']],mode_names[r['mode']],r['n'],
                    science.points(r['difference'])] for r in detail['distance']])
    reasons = {'other_unparseable':'其他无法解析', 'transport_failure':'基线链路失败',
               'unmatched_or_rejected_candidate':'未匹配或被剔除的候选', 'incomplete_pair':'缺少路由配对'}
    for entry in detail['distance_exclusions']:
        excluded = '、'.join(f'{reasons[k]} {len(ids)} 题' for k,ids in entry['excluded'].items()) or '0 题'
        lines.extend(['', f"留出{entry['group']}共有距离题 {entry['planned']} 道，四格之外有{excluded}。"])


def append_refusal_rates(lines, stage, sealed_rows):
    """One rate per dataset, original task and arm. Denominator counts all received replies."""
    rows = previous.dispositions(sealed_rows)
    titles = {'calibration':'开发校准', 'A':'A 留出', 'B':'B 编号'}
    names = {'dev':'开发集', 'h1':'留出一', 'h2':'留出二'}
    rendered = []
    for r in rows:
        rate = len(r['refused']) / r['received'] if r['received'] else None
        r['refusal_rate'] = rate
        arm = r['arm']
        if arm in ('R', 'RL'):
            arm = ('R_U32' if r['split'] == 'h2' else 'R_G32') + ('+L' if arm == 'RL' else '')
        elif arm == 'M':
            arm = 'M_N_32'
        rendered.append([names[r['split']], r['task'], arm, r['planned'], r['received'],
                         len(r['refused']), '—' if rate is None else f'{100*rate:.2f}%',
                         len(r['other_unparseable']), len(r['transport_failures'])])
    flow.save(f'{REVISION}/refusal_rates_{stage}.json', rows)
    lines.extend(['', f"{titles[stage]}按题型、条件的拒答率，分母为该格所属组收到的回答数。"])
    science.table(lines, ['题集','题型','条件','计划','收到','拒答','拒答率','其他无法解析','链路失败'], rendered)
