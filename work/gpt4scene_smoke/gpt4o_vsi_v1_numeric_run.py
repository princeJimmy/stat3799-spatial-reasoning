"""Run the published GPT-4o numeric protocol after both revised development gates pass."""
import argparse
import fcntl
from pathlib import Path
import subprocess
import time

import gpt4o_vsi_v1_workflow as flow
import gpt4o_vsi_v1_phase2 as phase2
from gpt4o_vsi_v1_direction import amended_report

PROTOCOL = 'numeric'
REVISION = 'revision_2'


def publish(label):
    """Retry Git publication only. All HTTP work stays outside this function."""
    for attempt in range(3):
        try:
            return flow.publish(label)
        except subprocess.CalledProcessError as exc:
            if exc.cmd[:2] != ['git','push'] or attempt == 2:
                raise
            print(f'Retrying Git push after attempt {attempt+1}',flush=True)
            time.sleep(2 ** attempt)


def verified_gates(probe, pilot):
    for name in ('MODEL_CHECK.json','PILOT.json'):
        path = flow.OUT / REVISION / name
        phase2.verify_published(path)
        gate = flow.read(f'{REVISION}/{name}')
        if gate.get('passed') is not True or gate.get('protocol', PROTOCOL) != PROTOCOL:
            raise ValueError('The authorized numeric gate has not passed: '+name)
    for cell, namespace in [(probe,'probe')]+[(c,'main') for c in pilot]:
        row = flow.transport.get_response(cell['cell_id'], PROTOCOL, namespace)
        if (row is None or row['status'] not in ('ok','transport_failure')
                or row['request_body_sha256'] != cell['body_sha256'][PROTOCOL]
                or row['part'] != 'A'):
            raise ValueError('Missing or changed pricing/probe receipt: '+cell['cell_id'])


def collect_then_seal(stage, cells, calibration=None):
    part = 'A' if stage == 'calibration' else stage
    path = flow.OUT/f'predictions_{stage}.json'
    # A seal and its digest are written separately. If just the seal exists
    # after an interruption, reconstruct it from immutable terminal receipts.
    if not path.with_suffix('.sha256').exists():
        rows = flow.transport.run_cells(cells,part,PROTOCOL,
            on_checkpoint=lambda:publish(f'Checkpoint GPT-4o numeric {part} responses'))
        flow.science.seal(stage,cells,{r['cell_id']:r for r in rows},PROTOCOL,calibration)
    publish('Seal GPT-4o numeric '+stage+' predictions before scoring')
    flow.science.published(path)


def preregister(calibration):
    draft = flow.OUT/'PREREGISTRATION_DRAFT.md'
    phase2.verify_published(draft)
    registered = draft.read_text().replace('确证预注册草稿','确证预注册',1)
    rule = ('启用，批内 Holm 校正四项' if calibration['enable_size_list'] else '停用，批内 Holm 校正三项')
    registered += (f"\n## 开发校准冻结值\n\n正式采用 numeric 备用协议。"
        f"面积系数 {calibration['coefficient']!r}，尺寸附清单{rule}。"
        f"校准参数 SHA256 为 {flow.sha(flow.OUT/'calibration_values.json')}。\n\n"
        '所有数值题在原提示末尾另起一行加上：\n\n'
        +flow.inputs.SUFFIX+'\n\n选择题沿用千问原提示及选项解析。数值题使用已冻结的 Kimi 任意空白首词解析，'
        '另以原解析器重算敏感性结果。原始探测和备用探测分别保留。新协议的十个定价格复用于开发校准。\n')
    path = flow.save('PREREGISTRATION.md',registered)
    flow.save('PREREGISTRATION.sha256',flow.sha(path)+'  PREREGISTRATION.md\n')
    publish('Preregister GPT-4o numeric holdout study after development calibration')
    phase2.verify_published(path)
    phase2.verify_published(path.with_suffix('.sha256'))


def report_state(probe):
    state = flow.summary()
    state['stage_diagnostics'] = {}
    for protocol,label in [('original','原协议兼容性探测'),(PROTOCOL,'备用协议兼容性探测')]:
        row = flow.transport.get_response(probe['cell_id'],protocol,'probe')
        state['stage_diagnostics'][label] = flow.diagnostics([probe],[row],protocol)
    return state


def final_report(part):
    flow.restore_report(part)
    # Resume a completed pytest step without spending again or changing a seal.
    receipt = flow.OUT/REVISION/f'pytest_{part}.json'
    if not receipt.exists():
        before = set(flow.OUT.glob('pytest_*.json'))
        subprocess.run([flow.sys.executable,'-B',str(flow.ROOT/'gpt4o_vsi_v1_tests.py')],cwd=flow.ROOT,check=True)
        new = set(flow.OUT.glob('pytest_*.json'))-before
        if len(new) != 1:
            raise RuntimeError('No unique pytest receipt')
        source, = new
        result = flow.read(source.name)
        if not result['passed']:
            raise RuntimeError('Tests did not pass')
        flow.save(f'{REVISION}/pytest_{part}.json',dict(source=source.name,source_sha256=flow.sha(source),
                  report_sha256=flow.sha(flow.OUT/f'REPORT_{part}.md'),counts=result['counts']))
    recorded = flow.read(f'{REVISION}/pytest_{part}.json')
    if (flow.sha(flow.OUT/recorded['source']) != recorded['source_sha256']
            or flow.sha(flow.OUT/f'REPORT_{part}.md') != recorded['report_sha256']):
        raise RuntimeError('Validated report or test receipt has changed')
    revision=publish(f'Report GPT-4o numeric VSI part {part}')
    phase2.verify_published(flow.OUT/f'REPORT_{part}.md')
    print(f'{part} published {revision}',flush=True)


def stage_a(probe, calibration_cells, all_formal):
    # Never overwrite the final combined README if this earlier stage is rerun.
    if (flow.OUT/'REPORT_B.md').exists() or (flow.OUT/'B_SKIPPED.md').exists():
        phase2.verify_published(flow.OUT/'REPORT_A.md')
        print('Part A already published',flush=True)
        return
    if not (flow.OUT/'REPORT_A.md').exists():
        collect_then_seal('calibration',calibration_cells)
        cal=flow.science.score_calibration()
        publish('Freeze GPT-4o numeric development calibration')
        flow.science.published(flow.OUT/'calibration_values.json')
        phase2.verify_published(flow.OUT/'CALIBRATION.md')
        preregister(cal)
        selected=[c for c in all_formal if c['arm']=='R' or cal['enable_size_list']]
        collect_then_seal('A',selected,cal)
        flow.science.score_a()
        flow.science.render_report(('A',),report_state(probe))
    final_report('A')


def stage_b(probe, numbering):
    phase2.verify_published(flow.OUT/'REPORT_A.md')
    phase2.verify_published(flow.OUT/REVISION/'pytest_A.json')
    cal=flow.science.published(flow.OUT/'calibration_values.json')
    if cal['protocol']!=PROTOCOL:
        raise ValueError('Frozen calibration protocol mismatch')
    if not (flow.OUT/'PREREGISTRATION_B.md').exists():
        ledger=flow.transport.ledger_snapshot()
        remaining=min(26-ledger['parts']['B']['exposure_usd'],58-ledger['total']['exposure_usd'])
        if remaining<22:
            note=f'B 启动前可用预算 ${remaining:.4f}，低于 $22。\n'
            flow.save('B_SKIPPED.md',note)
            flow.science.write(flow.OUT/'README.md',(flow.OUT/'REPORT_A.md').read_text()+'\n'+note,mutable=True)
            print('B skipped',publish('Document GPT-4o B remaining budget gate'),flush=True)
            return
    phase2.prepare_b()
    phase2.verify_published(flow.OUT/'PREREGISTRATION_B.md')
    phase2.verify_published(flow.OUT/'PREREGISTRATION_B.sha256')
    if not (flow.OUT/'REPORT_B.md').exists():
        collect_then_seal('B',numbering)
        flow.science.score_b()
        with amended_report():
            flow.science.render_report(('A','B'),report_state(probe))
    final_report('B')


def main(stage):
    from gpt4o_vsi_v1_numeric_guard import enforce
    lock_path=flow.OUT/'local_data/workflow.lock'
    with lock_path.open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        flow.check_frozen()
        cells=flow.inputs.load_cells()
        probe,pilot,cal,formal,numbering=flow.subset(cells)
        if {'probe':probe['cell_id'],'pricing':[c['cell_id'] for c in pilot]}!=flow.read('pilot_selection.json'):
            raise ValueError('Development selection differs from phase-one freeze')
        verified_gates(probe,pilot)
        try:
            with enforce():
                if stage=='A':
                    stage_a(probe,cal,formal)
                elif stage=='B':
                    stage_b(probe,numbering)
                else:
                    raise ValueError('Unrecognized stage')
        except (flow.transport.BudgetStop,flow.transport.InterruptedRun,flow.transport.RateLimitStop):
            publish('Preserve stopped GPT-4o numeric run and receipts')
            raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('A','B'))
    main(parser.parse_args().stage)
