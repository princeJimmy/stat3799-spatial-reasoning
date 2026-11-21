"""Apply the published November 22 amendment when resuming an eligible stage."""
import argparse
import fcntl

import gpt4o_vsi_v1_workflow as flow
from gpt4o_vsi_v1_direction import amended_report
from gpt4o_vsi_v1_live_guard import enforce


def verify_published(path):
    name = str(path.relative_to(flow.ROOT))
    if flow.git('rev-parse', 'origin/main:./' + name) != flow.git('hash-object', path):
        raise ValueError('Expected published input: ' + name)


def prepare_b():
    verify_published(flow.OUT/'REPORT_A.md')
    draft = flow.OUT/'revision_1/NUMBERING_DRAFT.md'
    verify_published(draft)
    verify_published(draft.with_suffix('.sha256'))
    if flow.sha(draft) != draft.with_suffix('.sha256').read_text().split()[0]:
        raise ValueError('Revised B draft digest mismatch')
    ledger = flow.transport.ledger_snapshot()
    remaining = min(26-ledger['parts']['B']['exposure_usd'], 58-ledger['total']['exposure_usd'])
    registered = flow.OUT/'PREREGISTRATION_B.md'
    if not registered.exists() and remaining < 22:
        return  # The frozen workflow records the budget skip.
    if not registered.exists():
        protocol = flow.read('calibration_values.json')['protocol']
        commit = flow.git('log','-1','--format=%H','--',flow.OUT/'REPORT_A.md')
        flow.save(registered.name, draft.read_text()+f'\n协议 {protocol}。A 报告提交 {commit}。\n'
                  +f'修订稿 SHA256 {flow.sha(draft)}，B 启动前可用预算 ${remaining:.4f}。\n')
    if not registered.read_text().startswith(draft.read_text()):
        raise ValueError('Registration does not incorporate the clarified direction rule')
    flow.save('PREREGISTRATION_B.sha256',flow.sha(registered)+'  PREREGISTRATION_B.md\n')
    flow.publish('Seal GPT-4o B registration with pre-probe direction clarification')


def main(stage):
    with (flow.OUT/'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        flow.check_frozen()
        if not flow.read('MODEL_CHECK.json')['passed']:
            raise SystemExit('Compatibility gate failed. See MODEL_CHECK.json and STOP_A.md.')
        if stage == 'B':
            prepare_b()
        with enforce(), amended_report():
            flow.execute(stage)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('A','B'))
    main(parser.parse_args().stage)
