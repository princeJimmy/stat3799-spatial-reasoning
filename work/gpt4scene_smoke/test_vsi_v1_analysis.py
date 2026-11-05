import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import vsi_v1_analysis as a


class AnalysisTest(unittest.TestCase):
    def test_references_remain_closed_until_terminal(self):
        with patch.object(a,'terminal_records',side_effect=ValueError('incomplete')), patch.object(a,'reference_rows') as refs:
            with self.assertRaises(ValueError):
                a.load_scored()
            refs.assert_not_called()

    def test_contrast_directions_pair_exclusion_and_interaction(self):
        scores={c:{} for c in a.i.CONDITIONS}
        for c in scores:
            for q in range(5):
                value = .2 if c.startswith('U') else .5
                if c.endswith('_4') and c.startswith('M'):
                    value += .1
                scores[c][q]=dict(score=value,scene_id=f'scene{q%2}')
        del scores['U_N_8'][4]
        r=a.compare(scores,a.contrasts()['markers_mean'])
        self.assertEqual(r['n'],4)
        self.assertAlmostEqual(r['difference'],1/3)
        self.assertAlmostEqual(a.compare(scores,a.contrasts()['markers_interaction_4_vs_32'])['difference'],.1)

    def test_bootstrap_sign_flip_scene_and_holm(self):
        null=a.inference([0.]*12,['a']*6+['b']*6)
        self.assertEqual(null['ci95'],[0.,0.])
        self.assertEqual(null['scene_ci95'],[0.,0.])
        self.assertEqual(null['p'],1.)
        positive=a.inference([1.]*30,['a']*15+['b']*15)
        self.assertLess(positive['p'],.001)
        self.assertEqual(a.holm([.01,.04,.03]),[.03,.06,.06])

    def test_contrasts_match_frozen_older_definition(self):
        # AST-extract only contrast definitions, avoiding old scoring dependencies.
        import ast
        source=(a.i.ROOT/'factors_v1_analysis.py').read_text()
        node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='contrasts')
        scope={'FRAMES':(32,8,4)}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<old-contrasts>','exec'),scope)
        current=a.contrasts();current.pop('visual_vs_text')
        self.assertEqual(current,scope['contrasts']())


if __name__=='__main__':
    unittest.main()
