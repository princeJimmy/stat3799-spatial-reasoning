"""Run GPT-4o VSI under revision six and publish separate metered cost and timeout diagnostics."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, contextmanager
import fcntl
from unittest.mock import patch

import gpt4o_vsi_v1_v5_run as v5
import gpt4o_vsi_v1_v5_supplement as supplement


flow, science, words, prior = v5.flow, v5.science, v5.words, v5.prior
REVISION = 'revision_6'
TIMEOUTS = ('ConnectTimeout', 'ReadTimeout', 'Timeout')
POLICY = (
    '费用超支按已返回 usage 的已知费用与同进度冻结估价比较，严格超出 20% 时停止。'
    '未知用量预留及在途预留计入 A $32、B $26、合计 $58 的硬上限。整轮外推费用仅供描述。'
    '连接和读取超时均设为 180 秒，按原响应头自适应并发，最多 4。'
    '全程按派发顺序检查任意连续 50 次请求尝试，连接超时超过 5 次即停止。'
    '该窗口包含既有尝试、探测和重试。读取超时单列。'
)


def transport_audit(ledger):
    """Use only start/settlement metadata. Each timeout is tracked through its own retry chain."""
    summary = ledger.snapshot()
    starts = defaultdict(list)
    for name, start in ledger.starts.items():
        starts[start['identity']].append((start['attempt'], name))
    for group in starts.values():
        group.sort()
    details = []
    for name, row in sorted(ledger.records.items()):
        if row['error'] not in TIMEOUTS:
            continue
        history = starts[row['identity']]
        subsequent = [(n, key) for n, key in history if n > row['attempt']]
        latest = ledger.records.get(history[-1][1])
        if latest is None:
            outcome = 'inflight'
        elif subsequent and latest['status'] == 'ok':
            outcome = 'received_after_retry'
        elif flow.transport.may_retry(ledger.history[row['identity']], row['namespace']):
            outcome = 'retry_pending'
        else:
            outcome = 'terminal_failure'
        details.append(dict(part=row['part'], identity=row['identity'], cell_id=row['cell_id'],
                            attempt=row['attempt'], timeout=row['error'], retry_attempts=[n for n,_ in subsequent],
                            final_attempt=history[-1][0], final_http_status=latest['http_status'] if latest else None,
                            outcome=outcome))
    parts = {}
    for part, costs in summary['parts'].items():
        local = [d for d in details if d['part'] == part]
        parts[part] = dict(**costs, retry_count=sum(s['part']==part and s['attempt']>1 for s in ledger.starts.values()),
                           timeouts={kind:sum(d['timeout']==kind for d in local) for kind in TIMEOUTS},
                           timeout_count=len(local), timeout_outcomes=dict(Counter(d['outcome'] for d in local)))
    return dict(parts=parts, total_budget=summary['total'], timeout_attempts=details)


def append_transport_report(lines, stage, audit=None):
    """The first report freezes that stage's snapshot, so resuming later cannot change its costs."""
    if not stage.isidentifier():
        raise ValueError('Invalid report stage')
    name = f'{REVISION}/transport_{stage}.json'
    if (flow.OUT/name).exists():
        if audit is not None:
            flow.save(name, audit)
        audit = flow.read(name)
    else:
        if audit is None:
            audit = transport_audit(flow.transport.Ledger())
        flow.save(name, audit)
    lines.extend(['', f'传输与费用（{stage}，金额均为美元，含既有探测）。超时按尝试计；'
                  '同一格多次超时会分别登记，预算按每次尝试的用量和预留累计。'])
    rows = []
    for part, values in audit['parts'].items():
        timeouts = values['timeouts']
        outcomes = values['timeout_outcomes']
        rows.append([part, values['attempt_count'], values['retry_count'],
                     f"{values['known_usd']:.7f}", f"{values['unknown_usd']:.7f}",
                     f"{values['inflight_usd']:.7f}", f"{values['exposure_usd']:.7f}",
                     timeouts['ConnectTimeout'], timeouts['ReadTimeout'], timeouts['Timeout'],
                     outcomes.get('received_after_retry', 0), outcomes.get('terminal_failure', 0),
                     outcomes.get('retry_pending', 0), outcomes.get('inflight', 0)])
    science.table(lines, ['部分','尝试','重试','已知费用','未知预留','在途','预算占用','连接超时','读取超时',
                          '未分类超时','超时后重试收到回答','超时后终结失败','超时后待重试','重试在途'], rows)
    return audit


@contextmanager
def methods():
    sha6 = flow.sha(flow.OUT/REVISION/'AMENDMENT.md')
    sha5 = flow.sha(flow.OUT/'revision_5/AMENDMENT.md')
    for stage in ('calibration', 'A', 'B'):
        path = flow.OUT/f'predictions_{stage}.json'
        if path.exists() and science.read(path).get('run_amendment_sha256') != sha6:
            raise ValueError('Existing predictions have a different run-amendment digest: ' + stage)
    method = f'{words.METHOD}\n\n{v5.MONITORING} 修订五 SHA256 为 `{sha5}`。\n\n{POLICY} 修订六 SHA256 为 `{sha6}`。'

    def preregister(calibration):
        with patch.object(words, 'METHOD', method + '\n\n### 留出集补充分析\n\n' + v5.SUPPLEMENT):
            words.registration_a(calibration)

    def add_rates(lines, stage):
        seal = science.published(flow.OUT/f'predictions_{stage}.json')
        supplement.append_refusal_rates(lines, stage, seal['rows'])
        return seal

    with ExitStack() as stack:
        stack.enter_context(patch.object(supplement, 'REVISION', REVISION))
        stack.enter_context(patch.object(words, 'METHOD', method))
        stack.enter_context(words.scoring_and_receipts())
        stack.enter_context(patch.object(v5.rate, 'REVISION', REVISION))
        stack.enter_context(patch.object(prior, 'REVISION', REVISION))
        stack.enter_context(patch.object(prior, 'preregister', preregister))
        stack.enter_context(patch.object(science.confirm_v1, 'route', v5.rate.route))
        stack.enter_context(patch.object(science, 'score_calibration', v5.rate.verified_fit))
        freeze, a_tables, b_tables = science.freeze, science.a_tables, science.b_tables

        def seal(path, data):
            if path.name in ('predictions_calibration.json','predictions_A.json','predictions_B.json'):
                data = dict(data, run_amendment_sha256=sha6, format_monitoring_amendment_sha256=sha5)
            elif path.name == 'CALIBRATION.md':
                lines = data.splitlines()
                add_rates(lines, 'calibration')
                append_transport_report(lines, 'calibration')
                data = '\n'.join(lines) + '\n'
            return freeze(path, data)

        def tables_a(lines, result):
            a_tables(lines, result)
            add_rates(lines, 'calibration')
            seal_a = add_rates(lines, 'A')
            supplement.append_supplement_a(lines, result, seal_a)
            append_transport_report(lines, 'A')

        def tables_b(lines, result):
            b_tables(lines, result)
            add_rates(lines, 'B')
            append_transport_report(lines, 'B')

        stack.enter_context(patch.object(science, 'freeze', seal))
        stack.enter_context(patch.object(science, 'a_tables', tables_a))
        stack.enter_context(patch.object(science, 'b_tables', tables_b))
        yield


def main(stage):
    from gpt4o_vsi_v1_v6_guard import enforce
    from gpt4o_vsi_v1_v6_preflight import verify
    from gpt4o_vsi_v1_v6_transport import enforce_timeout
    if stage not in ('A','B'):
        raise ValueError('Expected part A or B')
    with (flow.OUT/'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify()
        probe, pilot, calibration, formal, numbering = flow.subset(flow.inputs.load_cells())
        if dict(probe=probe['cell_id'], pricing=[c['cell_id'] for c in pilot]) != flow.read('pilot_selection.json'):
            raise ValueError('Frozen development selection changed')
        with patch.object(prior, 'REVISION', words.REVISION):
            prior.verified_gates(probe, pilot)
        try:
            with enforce_timeout(), enforce(), methods():
                if stage == 'A':
                    prior.stage_a(probe, calibration, formal)
                else:
                    prior.stage_b(probe, numbering)
        except (flow.transport.BudgetStop, flow.transport.InterruptedRun, flow.transport.RateLimitStop):
            prior.publish('Preserve revision six stop and settled GPT-4o attempts')
            raise


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('A','B'))
    main(cli.parse_args().stage)
