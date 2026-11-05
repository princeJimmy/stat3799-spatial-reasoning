import unittest
from vsi_v1_feasibility import coverage_gate, task_group, TASKS


class CoverageTest(unittest.TestCase):
    def test_direction_variants_are_one_of_eight_tasks(self):
        self.assertEqual(task_group('object_rel_direction_medium'), 'object_rel_direction')
        self.assertEqual(len(TASKS), 8)

    def test_both_coverage_requirements_are_necessary(self):
        rows = [dict(scene_name='s', question_type=t) for t in TASKS[:6] for _ in range(30)]
        self.assertFalse(coverage_gate(rows, {'s'})['passed'])
        rows += [dict(scene_name='s', question_type=TASKS[0]) for _ in range(220)]
        self.assertTrue(coverage_gate(rows, {'s'})['passed'])
        self.assertFalse(coverage_gate(rows, set())['passed'])

    def test_do_not_substitute_other_scan_of_same_room(self):
        rows = [dict(scene_name='scene0011_01', question_type=TASKS[0]) for _ in range(500)]
        self.assertEqual(coverage_gate(rows, {'scene0011_00'})['questions'], 0)


if __name__ == '__main__':
    unittest.main()
