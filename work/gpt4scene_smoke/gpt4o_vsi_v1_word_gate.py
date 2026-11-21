"""Rejudge the saved second diagnostic offline, then run only the frozen pricing cells."""
import argparse
from collections import Counter
import fcntl
import json

import gpt4o_vsi_v1_workflow as flow
from gpt4o_vsi_v1_numeric_gate import probe_gate
from gpt4o_vsi_v1_phase2 import verify_published
from gpt4o_vsi_v1_word_guard import enforce, pilot_gate
from gpt4o_vsi_v1_word_parser import extended_parser, inspect_answer


DIR = 'revision_3/'


def verify():
    flow.check_frozen()
    amendment = flow.OUT / DIR / 'AMENDMENT.md'
    for file in [amendment, amendment.with_suffix('.sha256')]:
        verify_published(file)
    if flow.sha(amendment) != amendment.with_suffix('.sha256').read_text().split()[0]:
        raise ValueError('Revision 3 amendment hash mismatch')
    for name in ['revision_2/implementation.json', DIR + 'implementation.json']:
        verify_published(flow.OUT / name)
        for path, expected in flow.read(name)['sha256'].items():
            if flow.sha(flow.ROOT / path) != expected:
                raise ValueError('Frozen source changed: ' + path)


def reparse(cell, row, previous):
    if not row or (cell['qid'], row['qid'], row['namespace'], row['protocol'], row['answer']) != (
            4386, 4386, 'probe', 'numeric', 'Two'):
        raise ValueError('Missing frozen second probe receipt')
    if row['request_body_sha256'] != cell['body_sha256']['numeric'] or previous['passed']:
        raise ValueError('Historical probe identity or status mismatch')
    with extended_parser():
        receipt = probe_gate(cell, row)
    unchanged = ('http_200', 'images_32', 'snapshot')
    if any(receipt['checks'][k] != previous['checks'][k] for k in unchanged):
        raise ValueError('Historical non-parser compatibility check changed')
    if previous['request_body_sha256'] != receipt['request_body_sha256']:
        raise ValueError('Historical probe request digest mismatch')
    receipt.update(rejudged_offline=True, new_api_requests=0,
                   primary_parser='revision_3', previous_parsed_number=previous['parsed_number'])
    return receipt


def pricing_result(pilot, calibration, formal, stopped=None):
    pairs = [(c, flow.transport.get_response(c['cell_id'], 'numeric')) for c in pilot]
    completed = [(c, r) for c, r in pairs if r]
    budget = flow.transport.ledger_snapshot()
    if len(completed) == len(pilot):
        ids = {c['cell_id'] for c in pilot}
        remaining = Counter(c['arm'] for c in calibration + formal if c['cell_id'] not in ids)
        with extended_parser():
            result = pilot_gate(pilot, [r for c, r in completed], 'numeric',
                                budget['parts']['A']['exposure_usd'], remaining)
    else:
        if stopped is None:
            raise ValueError('Missing final pricing records')
        result = dict(protocol='numeric', passed=False, received=sum(r['status']=='ok' for c,r in completed),
                      transport_failures=sum(r['status']!='ok' for c,r in completed))
    cells = []
    for c, r in completed:
        parsed = (inspect_answer(r, c['question_type'], flow.science.options_for(c))
                  if r['status'] == 'ok' else dict(value=None, category='transport_failure'))
        cells.append(dict(cell_id=c['cell_id'], arm=c['arm'], status=r['status'], usage=r['usage'],
                          answer=r.get('answer'), finish_reason=r['finish_reason'], **parsed))
    result.update(primary_parser='revision_3', cells=cells, planned=len(pilot), terminal=len(completed),
                  pending=[c['cell_id'] for c,r in pairs if not r], budget=budget)
    if stopped:
        result.update(passed=False, stop=stopped)
    return result


def run(stage):
    verify()
    probe, pilot, calibration, formal, _ = flow.subset(flow.inputs.load_cells())
    if flow.read('pilot_selection.json') != dict(probe=probe['cell_id'], pricing=[c['cell_id'] for c in pilot]):
        raise ValueError('Frozen pilot selection mismatch')
    destination = DIR + ('MODEL_CHECK.json' if stage == 'reparse' else 'PILOT.json')
    if not (flow.OUT / destination).exists():
        if stage == 'reparse':
            prior = flow.OUT / 'revision_2/MODEL_CHECK.json'
            verify_published(prior)
            raw = flow.OUT / 'runtime/responses/probe__numeric__dev_R_4386.json'
            verify_published(raw)
            receipt = reparse(probe, flow.transport.get_response(probe['cell_id'], 'numeric', 'probe'),
                              flow.read('revision_2/MODEL_CHECK.json'))
            receipt.update(source_sha256=flow.sha(raw), previous_check_sha256=flow.sha(prior))
        else:
            verify_published(flow.OUT / DIR / 'MODEL_CHECK.json')
            gate = flow.read(DIR + 'MODEL_CHECK.json')
            if not (gate['passed'] and gate['rejudged_offline'] and gate['new_api_requests'] == 0):
                raise ValueError('Offline probe receipt did not pass')
            stopped = None
            try:
                with enforce():
                    flow.transport.run_cells(pilot, 'A', 'numeric')
            except (flow.transport.InterruptedRun, flow.transport.BudgetStop, flow.transport.RateLimitStop) as exc:
                marker = flow.OUT / DIR / 'GUARD_STOP.json'
                if not marker.exists():
                    flow.publish('Preserve interrupted pricing stage before resumption')
                    raise
                stopped = dict(exception=type(exc).__name__, **flow.read(DIR + 'GUARD_STOP.json'))
            receipt = pricing_result(pilot, calibration, formal, stopped)
        flow.save(destination, receipt)
    receipt = flow.read(destination)
    if not receipt['passed']:
        flow.save(DIR + 'STOP_' + stage + '.json', dict(stage=stage, receipt=destination,
                  receipt_sha256=flow.sha(flow.OUT / destination), outcome=receipt))
    flow.publish('Record GPT-4o revision 3 ' + stage + ' before next stage')
    print(json.dumps(receipt, ensure_ascii=False), flush=True)
    return receipt['passed']


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=['reparse', 'pricing'])
    with (flow.OUT / 'local_data/workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raise SystemExit(0 if run(cli.parse_args().stage) else 2)
