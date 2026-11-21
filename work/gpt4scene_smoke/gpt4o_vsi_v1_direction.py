"""B reporting amendment. Consume only post-seal, already-scored B records."""
from contextlib import contextmanager
from statistics import mean

import gpt4o_vsi_v1_scoring as scoring


def baseline_summary(rows, difference):
    """Apply the 69-point threshold to every usable R score, including unpaired R."""
    ids = [row['qid'] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate B question')
    received = [dict(question_type=row['question_type'], score=row['scores']['R'])
                for row in rows if 'R' in row['scores']]
    raw = mean(row['score'] for row in received) if received else None
    excluded = sorted(row['qid'] for row in rows if 'R' not in row['scores'])
    if raw is None:
        direction = 'unavailable'
    elif raw < .69:
        direction = 'positive'
    elif raw > .69:
        direction = 'near_zero_or_negative'
    else:
        direction = 'at_threshold'
    return dict(planned=len(ids), received=len(received), missing_R_ids=excluded,
                R_micro_points=None if raw is None else 100*raw,
                R_official_macro_points=None if not received else 100*scoring.vsi.macro_score(received)['overall'],
                direction=direction, paired_effect_points=None if difference is None else 100*difference)


def describe(report):
    def fmt(value):
        return '不可估' if value is None else f'{value:.2f} 分'
    start = (f"B 的 R_G32 原帧基线在 {report['received']}/{report['planned']} 道题上逐题平均为 "
             f"{fmt(report['R_micro_points'])}。官方按任务平均为 "
             f"{fmt(report['R_official_macro_points'])}（描述性指标）。")
    change = report['paired_effect_points']
    direction = report['direction']
    if direction == 'unavailable':
        return start+'缺少可评分的 R 回答，方向预期无法判断。'
    if direction == 'at_threshold':
        return start+'基线恰为 69 分，预注册没有指定方向。'
    prediction = '正' if direction == 'positive' else '接近零或为负'
    if change is None:
        return start+f'编号效应的预期方向为{prediction}，没有可用配对。'
    if direction == 'positive':
        comparison = '与正向预期一致' if change > 0 else '与正向预期不一致'
    elif change <= 0:
        comparison = '与接近零或负向的预期一致'
    else:
        comparison = '实测差值为正，预注册未设“接近零”的界限'
    return start+f'预期编号效应为{prediction}，实际配对差值 {change:+.2f} 分，{comparison}。'


@contextmanager
def amended_report():
    """Substitute one reporting paragraph while preserving all frozen effect estimates/tables."""
    original_tables = scoring.b_tables
    def tables(lines, result):
        score = result['by_parser'][result['protocol']]
        report = baseline_summary(score['per_question'], score['effect']['difference'])
        if report['planned'] != 570:
            raise ValueError('Expected 570 sealed R question records')
        scoring.freeze(scoring.OUT/'B_direction.json', report)
        section = []
        original_tables(section, result)
        old = [i for i,line in enumerate(section) if line.startswith('看图基线 ')]
        expected = int(score['effect']['n'] > 0)
        if len(old) != expected:
            raise ValueError('Unexpected frozen B direction paragraph')
        if old:
            section[old[0]] = describe(report)
        else:
            section.extend(['', describe(report)])
        lines.extend(section)
    scoring.b_tables = tables
    try:
        yield
    finally:
        scoring.b_tables = original_tables
