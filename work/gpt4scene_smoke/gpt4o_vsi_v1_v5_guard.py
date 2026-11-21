"""Revision five's answer-rate gates. Only observed responses and frozen task IDs are used."""
from collections import Counter
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_rate_guard as prior


REVISION = 'revision_5'


class AnswerRates(prior.AnswerRates):
    def __init__(self, stage, cells):
        super().__init__(stage, cells)
        self.planned = Counter(
            c['question_type'] + '/' + c['arm'] if stage == 'calibration' else c['question_type']
            for c in self.cells.values()
        )

    def snapshot(self):
        result = super().snapshot()
        for name, group in result['groups'].items():
            terminal = group['received'] + group['transport_failure']
            group.update(planned=self.planned[name], terminal=terminal, complete=terminal == self.planned[name])
            group['rate_gate_active'] = group['received'] >= 30 or group['complete']
        return result

    def stop_reasons(self):
        result = self.snapshot()
        reasons = []
        for name, group in result['groups'].items():
            if not group['rate_gate_active']:
                continue
            received = group['received']
            if 100 * group['unparseable_excluding_refusal'] > 5 * received:
                reasons.append('non_refusal_unparseable_over_5pct:' + name)
            if 100 * group['refused'] > 40 * received:
                reasons.append('refusals_over_40pct:' + name)
        area = result.get('area_fit')
        if area and area['remaining'] == 0 and area['positive'] < area['minimum']:
            reasons.append('completed_area_group_has_fewer_than_10_positive_estimates')
        return reasons


def record_pause(reason, ledger):
    path = prior.flow.OUT / REVISION / 'PAUSE_NOTE.md'
    text = path.read_text() if path.exists() else '# GPT-4o VSI · revision 5 pauses\n'
    total = ledger.snapshot()['total']
    text += (f"\n{prior.transport.now()} {reason}. Known ${total['known_usd']:.6f}, "
             f"unknown reserve ${total['unknown_usd']:.6f}, exposure ${total['exposure_usd']:.6f}.\n")
    prior.transport._write(path, text, replace=True)


@contextmanager
def enforce():
    """Retain the frozen ledger, retry policy and transport's admission/settlement ordering."""
    with (patch.object(prior, 'AnswerRates', AnswerRates), patch.object(prior, 'REVISION', REVISION),
          patch.object(prior, 'record_pause', record_pause)):
        try:
            with prior.enforce():
                yield
        except prior.previous.GuardStop as exc:
            raise prior.previous.GuardStop('User review required: revision_5/GUARD_STOP.json') from exc
