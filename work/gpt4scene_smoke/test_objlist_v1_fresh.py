import unittest
from unittest.mock import Mock, patch

import objlist_v1_fresh as workflow


class FreshWorkflowTests(unittest.TestCase):
    def test_budget_stop_does_not_score_or_publish(self):
        with (patch('sys.argv', ['workflow', 'run']),
              patch.object(workflow.ex, 'run', return_value={'stop_reason': 'budget_stopped'}),
              patch.object(workflow, 'report'),
              patch.object(workflow, 'analyze') as analyze,
              patch.object(workflow, 'publish') as publish):
            with self.assertRaisesRegex(RuntimeError, 'budget_stopped'):
                workflow.main()
            analyze.assert_not_called()
            publish.assert_not_called()

    def test_selection_precedes_test_freeze_and_publication_follows_scoring(self):
        steps = Mock()
        with (patch('sys.argv', ['workflow', 'run']),
              patch.object(workflow, 'run_phase', steps.run_phase),
              patch.object(workflow, 'analyze', steps.analyze),
              patch.object(workflow.ex, 'freeze', steps.freeze),
              patch.object(workflow.ex, 'validate', steps.validate),
              patch.object(workflow, 'report'),
              patch.object(workflow, 'publish', steps.publish)):
            workflow.main()
        self.assertEqual([(m[0], m[1]) for m in steps.mock_calls], [
            ('run_phase', ('dev',)), ('analyze', ('select',)), ('freeze', ('test',)),
            ('validate', ('all',)), ('run_phase', ('test',)), ('analyze', ('test',)), ('publish', ()),
        ])
