"""Pin revision four to the unchanged price pilot, dispatch ledger and numeric request protocol."""
from collections import Counter, defaultdict
import gpt4o_vsi_v1_workflow as flow
from gpt4o_vsi_v1_phase2 import verify_published
from gpt4o_vsi_v1_word_gate import verify as verify_revision_three
from gpt4o_vsi_v1_word_parser import inspect_answer


DIR = 'revision_4/'


def verify():
    verify_revision_three()
    doc = flow.OUT / DIR / 'AMENDMENT.md'
    for path in [doc, doc.with_suffix('.sha256'), flow.OUT / DIR / 'implementation.json']:
        verify_published(path)
    if doc.with_suffix('.sha256').read_text().split() != [flow.sha(doc), doc.name]:
        raise ValueError('Revision four amendment digest mismatch')
    records = flow.read(DIR + 'implementation.json')
    for name, digest in records['sha256'].items():
        if flow.sha(flow.ROOT / name) != digest:
            raise ValueError('Revision four frozen input changed: ' + name)
    before = flow.read(DIR + 'resume_checkpoint.json')
    for name, digest in before['receipt_sha256'].items():
        if flow.sha(flow.OUT / name) != digest:
            raise ValueError('Pre-resumption checkpoint changed: ' + name)


def answered_groups(cells):
    """Label-free audit of terminal responses; no transport or reference reads."""
    groups = defaultdict(Counter)
    outcomes = []
    for c in cells:
        group = groups[(c['question_type'], c['arm'])]
        group['planned'] += 1
        r = flow.transport.get_response(c['cell_id'], 'numeric')
        if r is None:
            continue
        if r['status'] != 'ok':
            group['transport_failure'] += 1
            continue
        group['received'] += 1
        value = inspect_answer(r, c['question_type'], flow.science.options_for(c))
        kind = value['category']
        if kind != 'ok':
            group['refused' if kind == 'refusal' else 'other_unparseable'] += 1
            outcomes.append(dict(cell_id=c['cell_id'], task=c['question_type'], arm=c['arm'], category=kind))
        if c['question_type'] == flow.AREA and value['value'] is not None and value['value'] > 0:
            group['positive_area'] += 1
    fields = ('planned', 'received', 'refused', 'other_unparseable', 'positive_area', 'transport_failure')
    return dict(groups=[dict(task=t,arm=a,**{k:g[k] for k in fields}) for (t,a),g in sorted(groups.items())],
                exceptional_answers=outcomes)


def capture_resume():
    """Called once before the amended run; the resulting snapshot is never regenerated."""
    cal = flow.subset(flow.inputs.load_cells())[2]
    ledger = flow.transport.Ledger()
    totals = ledger.snapshot()['total']
    if set(ledger.starts) != set(ledger.records) or totals['attempt_count'] != 19:
        raise ValueError('Dispatch journal no longer matches the reviewed stop')
    groups = answered_groups(cal)
    expected = [('dev_R_3491','refusal')]
    if [(r['cell_id'],r['category']) for r in groups['exceptional_answers']] != expected:
        raise ValueError('Unexpected pre-resumption exceptional answers')
    if sum(g['received'] for g in groups['groups']) != 16:
        raise ValueError('Expected 16 terminal calibration responses')
    retry_id = 'main__numeric__dev_R_3487'
    history = ledger.history[retry_id]
    if (len(history) != 1 or history[0]['error'] != 'ConnectTimeout'
            or not flow.transport.may_retry(history,'main')
            or flow.transport.get_response('dev_R_3487','numeric') is not None):
        raise ValueError('Expected one recoverable connection timeout')
    files = [p for directory in ('attempt_starts','attempts','responses','checkpoints')
             for p in (flow.OUT / 'runtime' / directory).glob('*.json')]
    files += [flow.OUT / n for n in ['GUARD_STOP.json', 'revision_3/GUARD_STOP.json', 'revision_3/PILOT.json']]
    return dict(checkpoint_commit=flow.git('rev-parse','HEAD'), wire_protocol='numeric',
                budget_at_pause=totals, recoverable_attempt=retry_id+'__01',
                receipt_sha256={str(f.relative_to(flow.OUT)):flow.sha(f) for f in sorted(files)}, **groups)
