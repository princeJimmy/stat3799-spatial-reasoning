"""Run GPT-4o VSI part A or B from the published revision 3 gates."""
import argparse
import fcntl
from contextlib import ExitStack, contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_numeric_run as prior
from gpt4o_vsi_v1_phase2 import verify_published
from gpt4o_vsi_v1_word_parser import extended_parser

flow = prior.flow
REVISION = 'revision_3'
METHOD = (
    '数值题沿用 revision_2 的提示词，主分析使用 revision_3 扩展解析器。'
    '解析器按空白取首词，去末尾句点，直接解析数字或查英文数词表'
    '（zero 至 nineteen、整十及带连字符的十位与个位组合）。'
    '各条件使用同一解析器；范围、多词数字及无法解析的回答计零分。'
    '选择题保持原提示和选项解析。敏感性分析从相同原始回答重新使用 VSI 官方解析器，'
    '英文数词计零分，路由器校准参数固定。'
)


def registration_a(calibration):
    draft = flow.OUT / 'PREREGISTRATION_DRAFT.md'
    verify_published(draft)
    text = draft.read_text().replace('确证预注册草稿', '确证预注册', 1)
    rule = '启用，批内 Holm 校正四项' if calibration['enable_size_list'] else '停用，批内 Holm 校正三项'
    text += (
        '\n## 已冻结的开发校准与正式评分协议\n\n' + METHOD +
        '\n\n所有数值题在原提示文末另起一行追加以下要求。\n\n' + flow.inputs.SUFFIX +
        f"\n\n面积系数为 {calibration['coefficient']!r}，尺寸题清单{rule}。"
        f"校准文件 SHA256 为 `{flow.sha(flow.OUT / 'calibration_values.json')}`。"
        f"解析修订 SHA256 为 `{flow.sha(flow.OUT / REVISION / 'AMENDMENT.md')}`。"
        '对每批实际检验的 H1–H3 及适用时的 H4 同时给出官方解析器结果。\n'
    )
    publish_registration('PREREGISTRATION.md', text, 'Register GPT-4o holdouts with the frozen extended parser')


def publish_registration(name, text, message):
    path = flow.save(name, text)
    digest = path.with_suffix('.sha256')
    flow.save(digest.name, f'{flow.sha(path)}  {path.name}\n')
    prior.publish(message)
    verify_published(path)
    verify_published(digest)


def registration_b():
    verify_published(flow.OUT / 'REPORT_A.md')
    draft = flow.OUT / 'revision_1/NUMBERING_DRAFT.md'
    verify_published(draft)
    verify_published(draft.with_suffix('.sha256'))
    if draft.with_suffix('.sha256').read_text().split() != [flow.sha(draft), draft.name]:
        raise ValueError('B direction clarification digest mismatch')
    path = flow.OUT / 'PREREGISTRATION_B.md'
    prefix = draft.read_text() + '\n## 数值解析与官方敏感性分析\n\n' + METHOD + '\n'
    if path.exists():
        text = path.read_text()
        if not text.startswith(prefix):
            raise ValueError('B registration differs from the clarified draft or parser amendment')
    else:
        ledger = flow.transport.ledger_snapshot()
        remaining = min(26 - ledger['parts']['B']['exposure_usd'], 58 - ledger['total']['exposure_usd'])
        if remaining < 22:
            raise ValueError('B registration requires at least $22 of available budget')
        report_commit = flow.git('log', '-1', '--format=%H', '--', flow.OUT / 'REPORT_A.md')
        text = prefix + (
            '对 H_B 同时报告扩展解析器和官方解析器的配对效应、两种区间及检验结果。'
            f' A 报告提交 `{report_commit}`；启动前可用预算 ${remaining:.4f}。'
            f'首次请求前的方向修订稿 SHA256 为 `{flow.sha(draft)}`。'
            f"解析修订 SHA256 为 `{flow.sha(flow.OUT / REVISION / 'AMENDMENT.md')}`。\n"
        )
    publish_registration(path.name, text, 'Register GPT-4o numbering with the pre-probe direction rule and paired parser sensitivity')


@contextmanager
def scoring_and_receipts():
    """Keep the published scheduler, checkpoints, tests and wire namespace intact."""
    science = flow.science
    freeze, a_tables = science.freeze, science.a_tables
    spec = dict(revision=REVISION, amendment_sha256=flow.sha(flow.OUT / REVISION / 'AMENDMENT.md'),
                primary='numeric', sensitivity='original')
    for stage in ('calibration', 'A', 'B'):
        path = flow.OUT / f'predictions_{stage}.json'
        if path.exists() and science.read(path).get('parser_spec') != spec:
            raise ValueError(f'Prediction seal does not belong to the authorized parser: {stage}')

    def freeze_with_parser(path, data):
        if path.name in ('predictions_calibration.json', 'predictions_A.json', 'predictions_B.json'):
            data = dict(data, parser_spec=spec)
        return freeze(path, data)

    def explain_protocol(lines, result):
        lines.extend(['', METHOD,
                      '两次兼容性探测的原始回答分别为 “Two chairs.” 和 “Two”。'
                      '扩展解析器对第二次探测的答复离线得到 2。'])
        a_tables(lines, result)

    with ExitStack() as stack:
        stack.enter_context(extended_parser())
        stack.enter_context(patch.object(prior, 'REVISION', REVISION))
        stack.enter_context(patch.object(prior, 'preregister', registration_a))
        stack.enter_context(patch.object(prior.phase2, 'prepare_b', registration_b))
        stack.enter_context(patch.object(science, 'freeze', freeze_with_parser))
        stack.enter_context(patch.object(science, 'a_tables', explain_protocol))
        yield


def main(stage):
    from gpt4o_vsi_v1_word_gate import verify
    from gpt4o_vsi_v1_word_guard import enforce
    with (flow.OUT / 'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify()
        probe, pilot, calibration, formal, numbering = flow.subset(flow.inputs.load_cells())
        if dict(probe=probe['cell_id'], pricing=[c['cell_id'] for c in pilot]) != flow.read('pilot_selection.json'):
            raise ValueError('Development selection differs from phase-one freeze')
        with scoring_and_receipts():
            prior.verified_gates(probe, pilot)
            try:
                with enforce():
                    if stage == 'A':
                        prior.stage_a(probe, calibration, formal)
                    elif stage == 'B':
                        prior.stage_b(probe, numbering)
                    else:
                        raise ValueError('Unrecognized stage')
            except (flow.transport.BudgetStop, flow.transport.InterruptedRun, flow.transport.RateLimitStop):
                prior.publish('Preserve stopped GPT-4o revision 3 run and settled attempts')
                raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('A', 'B'))
    main(cli.parse_args().stage)
