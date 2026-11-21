"""Run only the authorized diagnostic call. Never dispatch a pricing or holdout cell."""
import hashlib
import json
from pathlib import Path

import gpt4o_vsi_v1_workflow as workflow


def main():
    workflow.check_frozen()
    for name in ('AMENDMENT.md', 'revision_1/NUMBERING_DRAFT.md', 'revision_1/NUMBERING_DRAFT.sha256'):
        path = workflow.OUT/name
        remote = workflow.git('rev-parse', 'origin/main:./'+str(path.relative_to(workflow.ROOT)))
        if remote != workflow.git('hash-object', path):
            raise ValueError('Publish pre-dispatch amendment first: '+name)
    draft = workflow.OUT/'revision_1/NUMBERING_DRAFT.md'
    if hashlib.sha256(draft.read_bytes()).hexdigest() != draft.with_suffix('.sha256').read_text().split()[0]:
        raise ValueError('Revised numbering draft changed')
    if (workflow.OUT/'MODEL_CHECK.json').exists():
        return
    cell, *_ = workflow.subset(workflow.inputs.load_cells())
    row, = workflow.transport.run_cells([cell],'A','original',namespace='probe')
    result = workflow.compatibility(cell,row)
    workflow.save('MODEL_CHECK.json',result)
    if not result['passed']:
        reason = {k:row.get(k) for k in ('http_status','error_code','error','ratelimit_headers','finish_reason')}
        workflow.save('PROBE_STOP.json',dict(reason=reason,checks=result['checks'],budget=workflow.transport.ledger_snapshot()))
        workflow.save('STOP_A.md', '# A 部分停止\n\n兼容性探测未通过。失败检查和 API 返回信息见 MODEL_CHECK.json、PROBE_STOP.json。\n')
    print(json.dumps(result,ensure_ascii=False),flush=True)
    workflow.publish('Record GPT-4o VSI compatibility probe and budget')


if __name__=='__main__':
    main()
