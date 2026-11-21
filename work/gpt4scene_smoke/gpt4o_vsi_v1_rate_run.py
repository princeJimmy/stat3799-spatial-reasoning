"""Resume the frozen GPT-4o VSI runs under the published revision 4 monitoring amendment."""
import argparse
from collections import defaultdict
from contextlib import ExitStack, contextmanager
import fcntl
from unittest.mock import patch

import gpt4o_vsi_v1_words_run as words

prior = words.prior
flow = words.flow
science = flow.science
REVISION = 'revision_4'


def dispositions(rows):
    """Record refusals and other unparseable responses as disjoint sets of cell IDs."""
    groups = defaultdict(list)
    for row in rows:
        groups[(row['split'], row['question_type'], row['arm'])].append(row)
    result = []
    for (split, task, arm), members in sorted(groups.items()):
        received = [r for r in members if r['status'] == 'ok']
        refused = sorted(r['cell_id'] for r in received if r['refused'])
        invalid = sorted(r['cell_id'] for r in received if not r['refused'] and r['parsed']['numeric'] is None)
        result.append(dict(split=split, task=task, arm=arm, planned=len(members), received=len(received),
                           refused=refused, other_unparseable=invalid, union_count=len(refused) + len(invalid),
                           transport_failures=sorted(r['cell_id'] for r in members if r['status'] != 'ok')))
    return result


def register_dispositions(stage, rows):
    data = dispositions(rows)
    flow.save(f'{REVISION}/answer_disposition_{stage}.json', data)
    return data


def append_dispositions(lines, stage):
    seal = science.published(flow.OUT / f'predictions_{stage}.json')
    details = register_dispositions(stage, seal['rows'])
    names = {'h1': '留出一', 'h2': '留出二', 'dev': '开发集'}
    rows = []
    for group in details:
        arm = group['arm']
        if arm in ('R', 'RL'):
            arm = ('R_U32' if group['split'] == 'h2' else 'R_G32') + ('+L' if arm == 'RL' else '')
        elif arm == 'M':
            arm = 'M_N_32'
        rows.append([names[group['split']], group['task'], arm, group['received'], len(group['refused']),
                     len(group['other_unparseable']), group['union_count'], len(group['transport_failures'])])
    lines.extend(['', f'按题型及条件登记回答（{stage}）。拒答与其他无法解析分开计数，每个收到的回答最多计一次。'])
    science.table(lines, ['题集', '题型', '条件', '收到', '拒答', '其他无法解析', '合计', '链路失败'], rows)


def positive_area_ids(rows):
    areas = [r for r in rows if r['question_type'] == science.router.ROOM and r['arm'] == 'R']
    if len(areas) != 14 or len({r['qid'] for r in areas}) != 14:
        raise ValueError('Expected 14 distinct area calibration cells')
    return sorted(r['qid'] for r in areas if r['status'] == 'ok' and not r['refused']
                  and science.router.fusion.positive(r['parsed']['numeric']))


def area_gate(ids):
    if len(ids) < 10:
        flow.save(f'{REVISION}/AREA_FIT_STOP.json', dict(required=10, available=len(ids), qids=ids))
        raise flow.transport.InterruptedRun(f'Only {len(ids)}/14 positive, parseable area estimates; minimum is 10')


def verified_fit():
    seal = science.published(flow.OUT / 'predictions_calibration.json')
    register_dispositions('calibration', seal['rows'])
    ids = positive_area_ids(seal['rows'])
    area_gate(ids)
    previous_freeze = science.freeze

    def check_before_freeze(path, data):
        if path.name == 'calibration_values.json':
            area = data['by_parser']['numeric']['area']
            if area['n_valid'] != len(ids) or sorted(area['valid_training_ids']) != ids:
                raise ValueError('Frozen coefficient fitter used different area IDs')
        return previous_freeze(path, data)

    with patch.object(science, 'freeze', check_before_freeze):
        return original_score_calibration()


original_score_calibration = science.score_calibration
original_route = science.confirm_v1.route


def route(task, base, listed, pool, coefficient, enabled, original_parser):
    # The caller has retained the raw answer and sealed its parser result. An empty
    # base is the frozen numeric representation of a refusal or unparseable answer.
    if task in (science.router.DIST, science.router.ROOM) and base == '':
        return dict(R=base, route=base), dict(answer=base, reason='missing_model_estimate_raw_fallback')
    return original_route(task, base, listed, pool, coefficient, enabled, original_parser)


@contextmanager
def amended_scoring():
    amendment = flow.OUT / REVISION / 'AMENDMENT.md'
    amend_sha = flow.sha(amendment)
    details = (' 校准、留出及 B 使用修订四的分组监测。拒答和无法解析计零，保留在收到回答的分母，'
               '并按题型及条件单列。面积校准至少需要 10 个已解析的正数估计。'
               '距离或面积路线无法取得模型估计时，保留模型原回答的计分表示。'
               f' 修订四 SHA256 为 `{amend_sha}`。')
    with ExitStack() as stack:
        stack.enter_context(patch.object(words, 'METHOD', words.METHOD + details))
        stack.enter_context(words.scoring_and_receipts())
        seals = {f'predictions_{stage}.json' for stage in ('calibration', 'A', 'B')}
        for name in seals:
            path = flow.OUT / name
            if path.exists() and science.read(path).get('run_amendment_sha256') != amend_sha:
                raise ValueError('Previously sealed predictions differ from revision 4: ' + name)
        freeze = science.freeze

        def stamp_predictions(path, data):
            if path.name in seals:
                data = dict(data, run_amendment_sha256=amend_sha)
            return freeze(path, data)

        stack.enter_context(patch.object(science, 'freeze', stamp_predictions))
        # The weights, raw payloads, word parser and the ten saved pricing results retain rev. 3.
        stack.enter_context(patch.object(prior, 'REVISION', REVISION))
        stack.enter_context(patch.object(science, 'score_calibration', verified_fit))
        stack.enter_context(patch.object(science.confirm_v1, 'route', route))
        a_tables, b_tables = science.a_tables, science.b_tables

        def report_a(lines, result):
            a_tables(lines, result)
            append_dispositions(lines, 'calibration')
            append_dispositions(lines, 'A')

        def report_b(lines, result):
            b_tables(lines, result)
            append_dispositions(lines, 'B')

        stack.enter_context(patch.object(science, 'a_tables', report_a))
        stack.enter_context(patch.object(science, 'b_tables', report_b))
        yield


def main(stage):
    from gpt4o_vsi_v1_rate_guard import enforce
    from gpt4o_vsi_v1_rate_preflight import verify
    with (flow.OUT / 'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify()
        probe, pilot, calibration, formal, numbering = flow.subset(flow.inputs.load_cells())
        selection = dict(probe=probe['cell_id'], pricing=[c['cell_id'] for c in pilot])
        if selection != flow.read('pilot_selection.json'):
            raise ValueError('Frozen development selection differs')
        with patch.object(prior, 'REVISION', words.REVISION):
            prior.verified_gates(probe, pilot)
        try:
            with enforce(), amended_scoring():
                if stage == 'A':
                    prior.stage_a(probe, calibration, formal)
                elif stage == 'B':
                    prior.stage_b(probe, numbering)
                else:
                    raise ValueError('Unrecognized stage')
        except (flow.transport.BudgetStop, flow.transport.InterruptedRun, flow.transport.RateLimitStop):
            prior.publish('Preserve revision 4 monitoring stop and settled GPT-4o attempts')
            raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('A', 'B'))
    main(cli.parse_args().stage)
