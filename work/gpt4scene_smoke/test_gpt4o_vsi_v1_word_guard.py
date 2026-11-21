"""Revision 3 live gate tests use only synthetic inputs and local receipts."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_word_guard as guard
from test_gpt4o_vsi_v1_live_guard import cell, receipt


t = guard.previous.transport
w = guard.previous.workflow


def answer(i, text, **fields):
    row = dict(receipt(i), answer=text, protocol='numeric', attempt=1)
    row.update(fields)
    return row


class WordGuardTests(unittest.TestCase):
    def test_accepts_words_and_charges_both_historical_probes_without_testing_their_formats(self):
        c = cell(0)
        monitor = guard.WordMonitor('A', [c], {('main', '0'), ('probe', '0')}, {('main', '0')}, True)
        for protocol in ('original', 'numeric'):
            monitor.observe(answer(0, 'old unknown', namespace='probe', protocol=protocol))
        monitor.observe(answer(0, 'Twenty-one.'))
        self.assertEqual(len(monitor.seen), 3)
        self.assertEqual(monitor.settled, 3 * t.scanqa.cost_nanos(receipt()['usage']))
        self.assertEqual(monitor.received, 1)
        self.assertIsNone(monitor.evaluate())

    def test_pilot_gate_fails_on_even_one_unparseable_answer(self):
        cs = [dict(cell(i), arm='RL' if i < 4 else 'R') for i in range(10)]
        with guard.extended_parser():
            for text, category in [('chairs', 'unparseable'), ('two point five', 'multiword_number'),
                                   ('10-12', 'range'), ("I can't determine.", 'refusal')]:
                rows = [answer(i, 'seven') for i in range(10)]
                rows[0]['answer'] = text
                result = guard.pilot_gate(cs, rows, 'numeric', 0.5, {'R':801, 'RL':249})
                self.assertEqual(result['format_issues'], [dict(cell_id='0', category=category)])
                self.assertFalse(result['passed'])
                self.assertFalse(result['use_fallback'])
            rows = [answer(i, 'seven') for i in range(10)]
            rows[0] = answer(0, '', status='transport_failure')
            self.assertTrue(guard.pilot_gate(cs, rows, 'numeric', 0.5, {'R':801, 'RL':249})['passed'])

    def test_first_format_stop_prevents_next_dispatch_and_resume(self):
        digest = hashlib.sha256(b'{}').hexdigest()
        cs = [dict(cell(i), body_sha256={'numeric':digest}) for i in range(10)]
        ids = {c['cell_id'] for c in cs}
        schedule = {('main', cid) for cid in ids} | {('probe', '0')}
        reply = dict(t.empty_result(None), status='ok', http_status=200, model=t.MODEL, answer='10 to 12',
                     finish_reason='stop', usage=receipt()['usage'])
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            with (patch.object(w, 'OUT', out), patch.object(t, 'OUT', out),
                  patch.object(w.inputs, 'load_cells', return_value=cs),
                  patch.object(w.inputs, 'body_bytes', return_value=b'{}'),
                  patch.object(guard.previous, 'plans', return_value=(schedule, ids)),
                  patch.object(t.scanqa, 'api_key', return_value='fake'),
                  patch.object(t, 'transmit', return_value=reply) as send):
                with self.assertRaises(guard.previous.GuardStop), guard.enforce():
                    t.run_cells(cs, 'A', 'numeric')
                self.assertEqual(send.call_count, 1)
                self.assertEqual(len(list((out/'runtime/responses').glob('*.json'))), 1)
                stop = t._read(out/'revision_3/GUARD_STOP.json')
                self.assertEqual(stop['offending_response']['category'], 'range')
                self.assertEqual(stop['offending_response']['cell_id'], cs[0]['cell_id'])
                with self.assertRaises(guard.previous.GuardStop), guard.enforce():
                    self.fail('Cannot resume after an unreviewed stop')
                self.assertEqual(send.call_count, 1)

    def test_keeps_cost_stop_when_answer_is_valid(self):
        m = guard.WordMonitor('A', [cell(0)], {('main', '0'), ('probe', '0')}, {('main', '0')}, True)
        m.observe(answer(0, 'Two', usage=dict(prompt_tokens=14000, completion_tokens=10)))
        self.assertIn('settled_exposure_over_120pct_of_matched_estimate', m.evaluate()['reasons'])
