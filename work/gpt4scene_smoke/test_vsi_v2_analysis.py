import unittest
from unittest.mock import patch
import numpy as np

import vsi_v1_analysis as old
import vsi_v1_scoring as s
import vsi_v2_analysis as a


class AnalysisChecks(unittest.TestCase):
    def test_reference_loader_stays_closed_until_terminal(self):
        with patch.object(a.base,'terminal_records',side_effect=ValueError('not terminal')),patch.object(a.base,'reference_rows') as refs:
            with self.assertRaises(ValueError):a.load_scored()
            refs.assert_not_called()

    def test_reuses_official_scorer(self):
        self.assertIs(a.base.s,s)
        self.assertEqual(s.score('A.','object_rel_distance','a'),1)
        self.assertEqual(s.score('100','object_abs_distance','100'),1)
        self.assertEqual(s.score('unknown','object_abs_distance','100'),0)

    def test_inference_matches_v1_function_exactly(self):
        values=[.4,.1,-.2,.7,0]*6;scenes=['a','b','c','a','b']*6
        self.assertEqual(a.inference(values,scenes),old.inference(values,scenes))
        self.assertEqual(a.holm([.01,.04,.03]),[.03,.06,.06])

    def test_pairwise_exclusion_and_contrast_signs(self):
        values=dict(M_N_32=.8,U_N_32=.6,R_G32=.5,R_U32=.4,T_0=.1)
        scores={c:{n:dict(score=value,scene_id='a' if n%2 else 'b') for n in range(5)} for c,value in values.items()}
        del scores['U_N_32'][4]
        h1=a.compare(scores,a.TERMS['H1']);h2=a.compare(scores,a.TERMS['H2']);h3=a.compare(scores,a.TERMS['H3'])
        self.assertEqual(h1['n'],4);self.assertAlmostEqual(h1['difference'],.2)
        self.assertEqual(h2['n'],5);self.assertAlmostEqual(h2['difference'],.3)
        self.assertAlmostEqual(h3['difference'],.1)
        self.assertAlmostEqual(a.compare(scores,a.TERMS['D1'])['difference'],-.1)
        self.assertAlmostEqual(a.compare(scores,a.TERMS['D3_M_N_32'])['difference'],.7)

    def test_tost_small_close_changes_equivalent(self):
        row=a.tost([.01,-.01]*20)
        self.assertTrue(row['equivalent']);self.assertLess(row['p'],.05)
        self.assertGreater(row['ci90'][0],-.03);self.assertLess(row['ci90'][1],.03)

    def test_tost_nonsignificant_difference_not_necessarily_equivalent(self):
        values=[.8,-.8]*20
        self.assertEqual(a.inference(values)['p'],1)
        self.assertFalse(a.tost(values)['equivalent'])

    def test_tost_clear_difference_and_degenerate_cases(self):
        self.assertFalse(a.tost([.1,.12]*20)['equivalent'])
        self.assertTrue(a.tost([0.]*10)['equivalent'])
        self.assertFalse(a.tost([.03]*8)['equivalent'])
        self.assertIsNone(a.tost([])['equivalent'])
        with self.assertRaises(ValueError):a.tost([np.nan,0])


if __name__=='__main__':unittest.main()
