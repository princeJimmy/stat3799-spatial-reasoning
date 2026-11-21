"""Verify revision six against the drained revision-five checkpoint without reading labels."""
import gpt4o_vsi_v1_v5_preflight as previous
from gpt4o_vsi_v1_phase2 import verify_published


flow = previous.flow
DIR = 'revision_6/'


def capture():
    ledger = flow.transport.Ledger()
    drained = flow.read('revision_5/AFTER_DRAIN.json')
    if ledger.snapshot() != drained['budget'] or ledger.starts.keys() != ledger.records.keys():
        raise ValueError('Expected the fully settled revision-five ledger')
    audit = previous.earlier.answered_groups(flow.subset(flow.inputs.load_cells())[2])
    if sum(g['received'] for g in audit['groups']) != drained['answers']['terminal']:
        raise ValueError('Pending or changed calibration responses at restart')
    files = [p for sub in ('attempt_starts','attempts','responses','checkpoints')
             for p in (flow.OUT/'runtime'/sub).glob('*.json')]
    return dict(checkpoint_commit=flow.git('rev-parse','HEAD'), budget=drained['budget']['total'],
                receipt_sha256={str(p.relative_to(flow.OUT)):flow.sha(p) for p in sorted(files)},
                **audit)


def verify():
    previous.verify()
    doc = flow.OUT/DIR/'AMENDMENT.md'
    for p in (doc, doc.with_suffix('.sha256'), flow.OUT/DIR/'implementation.json'):
        verify_published(p)
    if doc.with_suffix('.sha256').read_text().split() != [flow.sha(doc), doc.name]:
        raise ValueError('Revision six amendment checksum mismatch')
    for name, digest in flow.read(DIR+'implementation.json')['sha256'].items():
        if flow.sha(flow.ROOT/name) != digest:
            raise ValueError('Changed revision six input: '+name)
    for name, digest in flow.read(DIR+'resume_checkpoint.json')['receipt_sha256'].items():
        if flow.sha(flow.OUT/name) != digest:
            raise ValueError('Changed inherited attempt or checkpoint: '+name)
