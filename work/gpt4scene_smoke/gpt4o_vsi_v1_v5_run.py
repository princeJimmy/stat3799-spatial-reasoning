"""Run GPT-4o VSI using the fifth amendment and the original frozen request bodies."""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
from unittest.mock import patch

import gpt4o_vsi_v1_rate_run as rate

words, flow, science, prior = rate.words, rate.flow, rate.science, rate.prior
REVISION = 'revision_5'
MONITORING = (
    '修订五按收到的回答计算拒答率及剔除拒答后的其他无法解析数占全部收到回答的比例。'
    '每组收到至少 30 条时逐条监测；不足 30 条的组在所有格终结时判断。'
    '其他无法解析超过 5% 或拒答超过 40% 时停止。面积 R 组仅在 14 格全部终结时'
    '核查可解析且严格为正的回答是否至少 10 道。拒答、无法解析均计零，'
    '在评分分母中保留，每格只问一次（链路失败按冻结传输规则重试）。'
    '尺寸清单判定保留收到的配对拒答，按零分处理；面积系数沿用原拟合公式和正数筛选。'
    '距离、面积缺少模型估计时沿用修订四的原回答回退。各题型和条件报告拒答数、收到数及拒答率。'
)
SUPPLEMENT = (
    '两批留出集各在 GPT-4o 看图基线可解析且具备对应配对结果的题上，'
    '按主解析器重新计算 H1–H4 的逐题平均差值和 95% 区间（按题和按场景聚类 bootstrap，'
    '1000 次，seed 0）。H4 仅在尺寸附清单经校准启用时报告。'
    '补充结果不做 Holm 校正，不作确证判定。另按批次列出距离题四格的题数和路由增益：'
    '看图基线可解析作答或明确拒答，分别与唯一候选或多候选交叉。其他无法解析、'
    '链路失败或无候选的题另列以说明分母。主分析仍包含已收到的拒答和无法解析回答。'
)


@contextmanager
def methods():
    from gpt4o_vsi_v1_v5_supplement import append_refusal_rates, append_supplement_a

    amendment = flow.sha(flow.OUT / REVISION / 'AMENDMENT.md')
    sealed_names = {f'predictions_{stage}.json' for stage in ('calibration', 'A', 'B')}
    for name in sorted(sealed_names):
        path = flow.OUT / name
        if path.exists() and science.read(path).get('run_amendment_sha256') != amendment:
            raise ValueError('Previously sealed predictions differ from revision five: ' + name)
    method = words.METHOD + '\n\n' + MONITORING + f' 修订五 SHA256 为 `{amendment}`。'

    def preregister(calibration):
        with patch.object(words, 'METHOD', method + '\n\n### 留出集补充分析\n\n' + SUPPLEMENT):
            words.registration_a(calibration)

    def add_rates(lines, stage):
        seal = science.published(flow.OUT / f'predictions_{stage}.json')
        append_refusal_rates(lines, stage, seal['rows'])
        return seal

    with ExitStack() as stack:
        stack.enter_context(patch.object(words, 'METHOD', method))
        stack.enter_context(words.scoring_and_receipts())
        stack.enter_context(patch.object(rate, 'REVISION', REVISION))
        stack.enter_context(patch.object(prior, 'REVISION', REVISION))
        stack.enter_context(patch.object(prior, 'preregister', preregister))
        stack.enter_context(patch.object(science.confirm_v1, 'route', rate.route))
        stack.enter_context(patch.object(science, 'score_calibration', rate.verified_fit))
        freeze, a_tables, b_tables = science.freeze, science.a_tables, science.b_tables

        def seal(path, data):
            if path.name in sealed_names:
                data = dict(data, run_amendment_sha256=amendment)
            elif path.name == 'CALIBRATION.md':
                lines = data.splitlines()
                add_rates(lines, 'calibration')
                data = '\n'.join(lines) + '\n'
            return freeze(path, data)

        def tables_a(lines, result):
            a_tables(lines, result)
            add_rates(lines, 'calibration')
            seal_a = add_rates(lines, 'A')
            append_supplement_a(lines, result, seal_a)

        def tables_b(lines, result):
            b_tables(lines, result)
            add_rates(lines, 'B')

        stack.enter_context(patch.object(science, 'freeze', seal))
        stack.enter_context(patch.object(science, 'a_tables', tables_a))
        stack.enter_context(patch.object(science, 'b_tables', tables_b))
        yield


def main(stage):
    from gpt4o_vsi_v1_v5_guard import enforce
    from gpt4o_vsi_v1_v5_preflight import verify

    if stage not in ('A', 'B'):
        raise ValueError('Expected GPT-4o stage A or B')
    with (flow.OUT / 'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify()
        probe, pilot, calibration, formal, numbering = flow.subset(flow.inputs.load_cells())
        if dict(probe=probe['cell_id'], pricing=[c['cell_id'] for c in pilot]) != flow.read('pilot_selection.json'):
            raise ValueError('Development selection differs from initial freeze')
        with patch.object(prior, 'REVISION', words.REVISION):
            prior.verified_gates(probe, pilot)
        try:
            with enforce(), methods():
                if stage == 'A':
                    prior.stage_a(probe, calibration, formal)
                else:
                    prior.stage_b(probe, numbering)
        except (flow.transport.BudgetStop, flow.transport.InterruptedRun, flow.transport.RateLimitStop):
            prior.publish('Preserve revision five stop and settled GPT-4o attempts')
            raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('A', 'B'))
    main(cli.parse_args().stage)
