"""Verify revised probe pricing and format gates using synthetic cells only."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gpt4o_vsi_v1_numeric_guard as revision
from gpt4o_vsi_v1_live_guard import transport, workflow
from test_gpt4o_vsi_v1_live_guard import cell, receipt


class NumericGuardTests(unittest.TestCase):
    def test_same_probe_has_two_budgets_and_only_numeric_format(self):
        c = cell(0)
        keys = {('probe', c['cell_id'])}
        monitor = revision.NumericMonitor('A', [c], keys, keys)
        original = dict(receipt(), namespace='probe', answer='Two chairs.')
        numeric = dict(original, protocol='numeric', answer='2')
        for row in (original, numeric):
            monitor.observe(row)
        self.assertIsNone(monitor.evaluate())
        self.assertEqual(monitor.scheduled, monitor.seen)
        self.assertEqual(len(monitor.seen), 2)
        self.assertEqual((monitor.received, monitor.invalid), (1, 0))
        self.assertEqual(original['namespace'], 'probe')
        self.assertEqual(monitor.settled, 2 * transport.scanqa.cost_nanos(numeric['usage']))
        # A third attempt for the same numeric request is still charged against two estimates.
        monitor.observe(numeric)
        self.assertIn('settled_exposure_over_120pct_of_matched_estimate', monitor.evaluate()['reasons'])

    def test_B_uses_only_B_costs(self):
        cells = [cell(0)]
        main = {('main', '0')}
        monitor = revision.NumericMonitor('B', cells, main, main)
        monitor.observe(dict(receipt(), namespace='probe'))
        monitor.observe(dict(receipt(), protocol='numeric', part='B'))
        self.assertEqual(monitor.scheduled, main)
        self.assertEqual(monitor.seen, main)
        self.assertEqual(monitor.received, 1)

    def test_actual_runner_reuses_each_distinct_probe_after_restart(self):
        c = cell(0)
        c['body_sha256']['numeric'] = c['body_sha256']['original']
        key = {('probe', c['cell_id'])}
        def reply(_body, _key):
            r = receipt()
            for name in ('part','namespace','protocol','reserve_nanos','cell_id'):
                r.pop(name)
            r['answer'] = 'Two chairs.' if mock_send.call_count == 1 else '2'
            return r
        with tempfile.TemporaryDirectory() as folder, patch.object(workflow,'OUT',Path(folder)), \
             patch.object(transport,'OUT',Path(folder)), patch.object(workflow.inputs,'load_cells',return_value=[c]), \
             patch.object(revision.previous,'plans',return_value=(key,set())), \
             patch.object(workflow.inputs,'body_bytes',return_value=b'{}'), \
             patch.object(transport.scanqa,'api_key',return_value='fake'), \
             patch.object(transport,'transmit',side_effect=reply) as mock_send:
            transport.run_cells([c], 'A', 'original', namespace='probe')
            for _ in range(2):
                with revision.enforce():
                    row, = transport.run_cells([c], 'A', 'numeric', namespace='probe')
                    self.assertEqual(row['answer'], '2')
            self.assertEqual(mock_send.call_count, 2)
            self.assertEqual(transport.ledger_snapshot()['total']['attempt_count'], 2)
            self.assertFalse((Path(folder)/'GUARD_STOP.json').exists())
