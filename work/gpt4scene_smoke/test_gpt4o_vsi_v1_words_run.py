"""Exercise revision 3 using temporary artifacts and synthetic answers only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_words_run as run


class FormalProtocol(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.enterContext(patch.object(run.flow, 'OUT', self.out))
        (self.out / run.REVISION).mkdir()
        (self.out / run.REVISION / 'AMENDMENT.md').write_text('protocol document')

    def test_per_arm_seal_keeps_official_and_extended_results(self):
        with run.scoring_and_receipts():
            self.assertEqual(run.prior.REVISION, 'revision_3')
            for arm in ('R', 'RL', 'M'):
                cell = dict(qid=1, split='dev', scene_id='scene', arm=arm, cell_id=arm,
                            question_type='object_size_estimation')
                row = dict(cell_id=arm, status='ok', answer='Twenty-one.', finish_reason='stop')
                obs, = run.flow.science.observations([cell], {arm: row}, 'numeric')
                self.assertEqual(obs['parsed'], {'numeric': 21, 'original': None})
            run.flow.science.freeze(self.out / 'predictions_A.json', dict(rows=[obs]))
        data = run.flow.science.read(self.out / 'predictions_A.json')
        self.assertEqual(data['parser_spec']['revision'], 'revision_3')
        self.assertEqual(data['parser_spec']['amendment_sha256'], run.flow.sha(self.out / run.REVISION / 'AMENDMENT.md'))
        self.assertEqual(run.prior.REVISION, 'revision_2')
        with run.scoring_and_receipts():
            pass  # matching prediction metadata is safe to resume

    def test_prior_prediction_seal_cannot_be_used(self):
        (self.out / 'predictions_calibration.json').write_text('{"protocol":"numeric"}')
        with self.assertRaisesRegex(ValueError, 'authorized parser'):
            with run.scoring_and_receipts():
                self.fail('A seal from a different revision must stop before dispatch or scoring')

    def test_registrations_state_decision_sensitivity_and_original_b_rule(self):
        self.enterContext(patch.object(run, 'verify_published'))
        publish = self.enterContext(patch.object(run.prior, 'publish'))
        (self.out / 'PREREGISTRATION_DRAFT.md').write_text('确证预注册草稿 H1 H2 H3 H4')
        (self.out / 'calibration_values.json').write_text('{}')
        run.registration_a(dict(enable_size_list=False, coefficient=1.5))
        a = (self.out / 'PREREGISTRATION.md').read_text()
        self.assertIn(run.METHOD, a)
        self.assertIn(run.flow.inputs.SUFFIX, a)
        self.assertIn('停用，批内 Holm 校正三项', a)
        revised = self.out / 'revision_1/NUMBERING_DRAFT.md'
        revised.parent.mkdir()
        run.flow.science.freeze(revised, '69 分基于 R_G32 的 570 题逐题平均。')
        self.enterContext(patch.object(run.flow, 'git', return_value='a-commit'))
        self.enterContext(patch.object(run.flow.transport, 'ledger_snapshot', return_value=dict(
            parts={'B': {'exposure_usd': 0}}, total={'exposure_usd': 30})))
        run.registration_b()
        b = (self.out / 'PREREGISTRATION_B.md').read_text()
        self.assertTrue(b.startswith(revised.read_text()))
        self.assertIn('H_B', b)
        self.assertIn(run.METHOD, b)
        self.assertIn('a-commit', b)
        run.registration_b()
        self.assertEqual((self.out / 'PREREGISTRATION_B.md').read_text(), b)
        self.assertEqual(publish.call_count, 3)
