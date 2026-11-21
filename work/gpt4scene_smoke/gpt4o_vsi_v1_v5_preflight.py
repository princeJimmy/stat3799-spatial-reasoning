"""Verify the fifth amendment and the immutable records inherited at restart."""
import gpt4o_vsi_v1_rate_preflight as earlier
from gpt4o_vsi_v1_phase2 import verify_published


flow = earlier.flow
DIR = 'revision_5/'


def capture():
    ledger = flow.transport.Ledger()
    drained = flow.read('revision_4/AFTER_DRAIN.json')
    if ledger.snapshot() != drained['budget'] or ledger.starts.keys() != ledger.records.keys():
        raise ValueError('Expected the settled revision-four ledger')
    cells = flow.subset(flow.inputs.load_cells())[2]
    audit = earlier.answered_groups(cells)
    if sum(row['received'] for row in audit['groups']) != drained['answers']['terminal']:
        raise ValueError('Calibration receipts differ from the drained checkpoint')
    files = [p for directory in ('attempt_starts','attempts','responses','checkpoints')
             for p in (flow.OUT / 'runtime' / directory).glob('*.json')]
    return dict(checkpoint_commit=flow.git('rev-parse','HEAD'), wire_protocol='numeric',
                budget=drained['budget']['total'], **audit,
                receipt_sha256={str(p.relative_to(flow.OUT)):flow.sha(p) for p in sorted(files)})


def verify():
    earlier.verify()
    doc = flow.OUT / DIR / 'AMENDMENT.md'
    for path in (doc, doc.with_suffix('.sha256'), flow.OUT / DIR / 'implementation.json'):
        verify_published(path)
    if doc.with_suffix('.sha256').read_text().split() != [flow.sha(doc),doc.name]:
        raise ValueError('Revision five amendment checksum mismatch')
    for name, expected in flow.read(DIR + 'implementation.json')['sha256'].items():
        if flow.sha(flow.ROOT/name) != expected:
            raise ValueError('Changed revision five input: ' + name)
    for name, expected in flow.read(DIR + 'resume_checkpoint.json')['receipt_sha256'].items():
        if flow.sha(flow.OUT/name) != expected:
            raise ValueError('Changed inherited response or dispatch receipt: ' + name)
