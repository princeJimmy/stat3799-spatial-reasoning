import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_v3_resume36 as m


class AmendmentTests(unittest.TestCase):
    def gate(self):
        return dict(projected_test_cny=21.874776, invalid_rate=.05, invalid=2,
                    total=40, invalid_cells=[], conditions={})

    def test_new_gate_uses_known_usage_only_but_keeps_uncertainty(self):
        ledger=dict(total_known_usage_cny=.396346,total_unknown_reserve_cny=6.059638)
        value=m.gate_value(self.gate(),ledger)
        self.assertTrue(value['passed'])
        self.assertAlmostEqual(value['projected_total_known_usage_cny'],22.271122)
        self.assertEqual(value['retained_unknown_cny'],6.059638)
        self.assertEqual(value['hard_limit_cny'],36)
        with patch.object(m,'PILOT_USAGE_LIMIT_MICROCNY',22_271_121):
            self.assertFalse(m.gate_value(self.gate(),ledger)['passed'])
        self.assertFalse(m.gate_value(dict(self.gate(),invalid_rate=.051),ledger)['passed'])

    def test_plan_only_adds_integrity_checks_without_changing_cells(self):
        original=dict(cells=[dict(generation={'model':'fixed'},prompt='frozen',images=['one'])],
                      sources={'old':'digest'},budget_cny=30)
        with patch.object(m,'ORIGINAL_LOAD_PLAN',return_value=original),\
             patch.object(m,'verify',return_value={'sources':{'new':'newdigest'}}),\
             patch.object(m.i,'sha',return_value='digest'):
            value=m.amended_load_plan('test')
        self.assertEqual(value['cells'],original['cells'])
        self.assertEqual(value['budget_cny'],30)
        self.assertEqual(value['sources']['old'],'digest')
        self.assertEqual(value['sources']['new'],'newdigest')
        self.assertEqual(original['sources'],{'old':'digest'})

    def test_gate_redirect_is_narrow_and_validated(self):
        def read(path):return str(path)
        with patch.object(m,'verify') as check,patch.object(m,'ORIGINAL_READ',side_effect=read):
            self.assertEqual(m.amended_read(m.OUT/'pilot_gate.json'),str(m.GATE))
            check.assert_called_once()
            self.assertEqual(m.amended_read(m.OUT/'anything_else.json'),str(m.OUT/'anything_else.json'))
            self.assertEqual(check.call_count,1)
        with patch.object(m,'verify',side_effect=ValueError('changed')):
            with self.assertRaisesRegex(ValueError,'changed'):m.amended_read(m.OUT/'pilot_gate.json')

    def test_hard_limit_includes_prior_reserve_and_stops_before_dispatch(self):
        carry=dict(prior_attempts=7,prior_exposure_microcny=6_012_578,
                   prior_known_cost_microcny=12_578,prior_unknown_microcny=6_000_000)
        limit=m.HARD_LIMIT_MICROCNY-carry['prior_exposure_microcny']
        cell=dict(cell_id='test_one',cell_sha256='same',images=[],image_sha256=[],
                  config='T_0',stage='test',phase='test',scene_id='scene',qid=1,reserved_cost_microcny=20_000)
        for extra,expected in ((0,True),(1,False)):
            with self.subTest(extra=extra),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                with patch.object(m.r.engine,'OUT',root),patch.object(m.r.base,'PRIVATE',root),\
                     patch.object(m.r.engine,'BUDGET_MICROCNY',limit),\
                     patch.object(m.AmendedClient,'carry',carry),\
                     patch.object(m.r.engine,'write',m.amended_write):
                    client=m.AmendedClient('https://example.invalid','test-only',m.r.FrozenGuard({}))
                    amount=limit-cell['reserved_cost_microcny']+extra
                    client.accounting={'previous':dict(original_reserve_microcny=amount,
                        settled_known_microcny=amount,uncertain_reserve_microcny=0,inflight=False)}
                    client.reserved=amount
                    row=client.admit(cell,1,root/'request.json')
                    self.assertEqual(row is not None,expected)
                    snapshot=client.budget_snapshot()
                    self.assertEqual(snapshot['budget_cny'],36)
                    self.assertLessEqual(snapshot['total_exposure_cny'],36)
                    self.assertEqual(snapshot['total_unknown_reserve_cny'],6+(0.02 if expected else 0))
                    if expected:self.assertAlmostEqual(snapshot['total_exposure_cny'],36)
                    else:
                        self.assertEqual(client.reason,'budget_stopped')
                        self.assertFalse((root/'attempt_starts/test_one_1.json').exists())

    def test_unchanged_unknown_dispatch_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'attempt_starts').mkdir()
            cell=dict(cell_id='interrupted',cell_sha256='same')
            (root/'attempt_starts/interrupted_1.json').write_text(json.dumps(dict(cell_sha256='same')))
            with patch.object(m.r.engine,'OUT',root):
                self.assertEqual(m.r.engine.state(cell),'unknown_dispatch')

    def test_report_keeps_pilot_archive_and_changes_only_budget_context(self):
        import vsi_v3_analysis as analysis
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for name in ('README.md','README_PILOT_STOP.md'):
                (root/name).write_text('prior report\n')
            def original(result,excluded):
                self.assertEqual((result,excluded),({'test':True},0))
                (analysis.OUT/'README.md').write_text('Original statistical tables\n预算占用¥28/¥30；不等于实际扣费。\n')
            with patch.object(m,'OUT',root),patch.object(m.i,'LOCAL',root),\
                 patch.object(m,'ORIGINAL_RENDER',original,create=True):
                m.render_final_report({'test':True},0)
            self.assertEqual((root/'README_PILOT_STOP.md').read_text(),'prior report\n')
            final=(root/'README.md').read_text()
            self.assertIn('Original statistical tables',final)
            self.assertIn('¥28/¥36',final)
            self.assertNotIn('/¥30；',final)
            self.assertIn('AMENDMENT.md',final)


if __name__=='__main__':unittest.main()
