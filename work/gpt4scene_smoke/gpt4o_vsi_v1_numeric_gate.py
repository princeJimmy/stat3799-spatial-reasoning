"""Run either the authorized second diagnostic or its ten frozen pricing cells."""
import argparse
from collections import Counter
import fcntl
import json

import gpt4o_vsi_v1_workflow as flow
from gpt4o_vsi_v1_phase2 import verify_published
from gpt4o_vsi_v1_numeric_guard import enforce


def verify():
    flow.check_frozen()
    doc = flow.OUT/'revision_2/AMENDMENT.md'
    verify_published(doc)
    verify_published(doc.with_suffix('.sha256'))
    if flow.sha(doc) != doc.with_suffix('.sha256').read_text().split()[0]:
        raise ValueError('Amendment digest mismatch')


def probe_gate(cell, row):
    prompt = flow.inputs.prompt_for(cell,'numeric')
    receipt = flow.compatibility(dict(cell,prompt=prompt),row)
    value = flow.science.parsed(row['answer'],cell['question_type'],'numeric')
    receipt['checks']['parsed'] = (value is not None and row['finish_reason']=='stop'
                                   and not flow.science.refusal(row))
    receipt.update(protocol='numeric',answer=row['answer'],parsed_number=value,finish_reason=row['finish_reason'],
                   http_error=row.get('error'),request_body_sha256=cell['body_sha256']['numeric'],
                   passed=all(receipt['checks'].values()))
    return receipt


def run(stage):
    verify()
    probe,pilot,calibration,formal,_ = flow.subset(flow.inputs.load_cells())
    output = 'revision_2/'+('MODEL_CHECK.json' if stage=='probe' else 'PILOT.json')
    if not (flow.OUT/output).is_file():
        with enforce():
            if stage=='probe':
                previous = flow.transport.get_response(probe['cell_id'],'original','probe')
                if probe['qid']!=4386 or previous['answer']!='Two chairs.':
                    raise ValueError('Historical diagnostic mismatch')
                row, = flow.transport.run_cells([probe],'A','numeric',namespace='probe')
                result = probe_gate(probe,row)
            else:
                gate=flow.OUT/'revision_2/MODEL_CHECK.json'
                verify_published(gate)
                if not json.loads(gate.read_bytes())['passed']:
                    raise ValueError('Second diagnostic failed; pricing cannot start')
                rows=flow.transport.run_cells(pilot,'A','numeric')
                completed={c['cell_id'] for c in pilot}
                remaining=Counter(c['arm'] for c in calibration+formal if c['cell_id'] not in completed)
                result=flow.pilot_gate(pilot,rows,'numeric',flow.transport.ledger_snapshot()['parts']['A']['exposure_usd'],remaining)
                result['diagnostics']=flow.diagnostics(pilot,rows,'numeric')
                result['cells']=[dict(cell_id=c['cell_id'],status=r['status'],usage=r['usage'],finish_reason=r['finish_reason'])
                                 for c,r in zip(pilot,rows,strict=True)]
        flow.save(output,result)
    result=flow.read(output)
    if not result['passed']:
        flow.save('revision_2/STOP_'+stage+'.json',dict(stage=stage,outcome=result,
                  budget=flow.transport.ledger_snapshot()))
    print(json.dumps(result,ensure_ascii=False),flush=True)
    flow.publish('Record GPT-4o numeric '+stage+' result before next stage')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['probe','pricing'])
    args=parser.parse_args()
    with (flow.OUT/'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            run(args.stage)
        except (flow.transport.InterruptedRun,flow.transport.BudgetStop,flow.transport.RateLimitStop):
            flow.publish('Preserve stopped numeric gate and settled attempts')
            raise
