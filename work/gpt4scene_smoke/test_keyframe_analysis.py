"""Synthetic-only offline checks for fixed-denominator, reference-gated scoring."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import keyframe_analysis as analysis


class KeyframeAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.manifest = {"cases": [
            {"case_id": f"Q{i+1:02d}", "sample_id": f"scanqa:val:synthetic_scene_{i}:{i}",
             "dataset": "scanqa", "qid": i, "scene_id": f"synthetic_scene_{i}",
             "prompt": "How many synthetic objects?", "annotation_index": i}
            for i in range(3)]}
        self.annotations = [{"scene_id": case["scene_id"], "qid": case["qid"], "prompt": case["prompt"],
                             "ref_captions": ["two"]} for case in self.manifest["cases"]]
        self.plan = {"question_count": 3, "model": "synthetic-model", "endpoint": "https://invalid.example",
                     "generation": {"max_tokens": 256}, "pricing": {"currency": "CNY",
                     "input_per_million": 1, "output_per_million": 10, "source": "SYNTHETIC_UNIT_TEST_ONLY"}}
        self.ledger = {"experiment": "SYNTHETIC_UNIT_TEST_ONLY", "records": {
            f"{case['case_id']}_{arm}": {"status": "ok", "answer": "2", "api_called": True,
                 "parsed": {"selected_frame_ids": ["frame_1"], "check": "Synthetic test."},
                 "elapsed_seconds": 1.5, "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
                 "request_id": "synthetic-request"}
            for case in self.manifest["cases"] for arm in analysis.ARMS}}
        self.paths = {name: self.directory / f"{name}.json" for name in ("manifest", "plan", "ledger", "reference")}

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")

    def persist(self):
        self.write(self.paths["manifest"], self.manifest)
        self.write(self.paths["reference"], self.annotations)
        self.plan["manifest_sha256"] = hashlib.sha256(self.paths["manifest"].read_bytes()).hexdigest()
        self.plan["reference_source_sha256"] = hashlib.sha256(self.paths["reference"].read_bytes()).hexdigest()
        self.write(self.paths["plan"], self.plan)
        self.ledger["plan_sha256"] = hashlib.sha256(self.paths["plan"].read_bytes()).hexdigest()
        self.write(self.paths["ledger"], self.ledger)

    def report(self):
        return analysis.analyze(self.manifest, self.plan, self.ledger, self.annotations)

    def test_strict_normalized_em_for_count_with_all_questions_in_denominator(self):
        self.ledger["records"]["Q01_A"]["answer"] = "UNKNOWN"
        self.ledger["records"]["Q02_A"]["answer"] = "There are two objects"
        self.ledger["records"]["Q03_A"]["answer"] = "2"
        report = self.report()
        self.assertEqual(report["arms"]["A"]["correct"], 1)
        self.assertEqual(report["arms"]["A"]["denominator"], 3)
        self.assertEqual(report["arms"]["A"]["unknown"], 1)
        self.assertEqual(report["arms"]["A"]["invalid_output"], 1)
        self.assertEqual(report["rows"][2]["A"]["pred_normalized"], "two")
        self.assertEqual(report["rows"][2]["A"]["selected_frame_ids"], ["frame_1"])
        self.assertEqual(report["rows"][2]["A"]["check"], "Synthetic test.")

    def test_invalid_or_request_failed_cells_never_receive_fallback_answers(self):
        self.ledger["records"]["Q01_B"].update(status="invalid_output", answer="2")
        self.ledger["records"]["Q02_B"].update(status="http_error", answer="2", usage=None)
        self.ledger["records"]["Q03_B"].update(status="blocked_initial", answer=None, api_called=False, usage=None)
        report = self.report()
        summary = report["arms"]["B"]
        self.assertEqual((summary["correct"], summary["denominator"]), (0, 3))
        self.assertEqual((summary["invalid_output"], summary["request_failed"], summary["blocked_or_unattempted"]), (1, 1, 1))

    def test_pair_changes_count_corrections_and_regressions(self):
        self.ledger["records"]["Q01_A"]["answer"] = "1"
        self.ledger["records"]["Q02_B"]["answer"] = "1"
        self.ledger["records"]["Q03_B"]["answer"] = "UNKNOWN"
        report = self.report()
        pair = report["paired_changes"]["B_vs_A"]
        self.assertEqual((pair["corrected"], pair["regressed"], pair["net_correct_change"]), (1, 2, -1))
        self.assertEqual(pair["corrected_case_ids"], ["Q01"])
        self.assertEqual(pair["regressed_case_ids"], ["Q02", "Q03"])

    def test_shared_initial_counted_once_in_each_pipeline_and_once_in_actual(self):
        report = self.report()
        for pipeline in report["full_pipelines"].values():
            self.assertEqual(pipeline["api_calls"], 6)
            self.assertEqual(pipeline["total_tokens"], 72)
            self.assertAlmostEqual(pipeline["estimated_cost"], 0.00018)
        self.assertEqual(report["actual_experiment_resources"]["api_calls"], 9)
        self.assertEqual(report["actual_experiment_resources"]["total_tokens"], 108)
        self.assertAlmostEqual(report["actual_experiment_resources"]["estimated_cost"], 0.00027)
        self.assertEqual(report["rows"][0]["pipelines"]["A+C"]["total_tokens"], 24)

    def test_missing_usage_is_unknown_not_zero_and_does_not_hide_known_part(self):
        self.ledger["records"]["Q01_C"].update(status="transport_error", answer=None, usage=None)
        report = self.report()
        total = report["actual_experiment_resources"]
        self.assertIsNone(total["total_tokens"])
        self.assertIsNone(total["estimated_cost"])
        self.assertEqual(total["known_total_tokens"], 96)
        self.assertEqual(total["called_records_with_unknown_cost"], 1)
        self.assertGreater(total["known_estimated_cost"], 0)

    def test_blocked_cell_has_zero_cost_and_no_api_charge(self):
        self.ledger["records"]["Q01_C"].update(status="blocked_initial", answer=None, usage=None, api_called=False)
        report = self.report()
        self.assertEqual(report["rows"][0]["C"]["resources"]["estimated_cost"], 0)
        self.assertEqual(report["actual_experiment_resources"]["api_calls"], 8)
        self.assertIsNotNone(report["actual_experiment_resources"]["estimated_cost"])

    def test_tier_rates_follow_prompt_length_and_out_of_range_is_unknown(self):
        self.plan["pricing"]["tiers"] = [
            {"max_input_tokens": 32000, "input_per_million": 1, "output_per_million": 10},
            {"max_input_tokens": 128000, "input_per_million": 1.5, "output_per_million": 15},
        ]
        self.ledger["records"]["Q01_A"]["usage"] = {"prompt_tokens": 40000, "completion_tokens": 2}
        self.ledger["records"]["Q02_A"]["usage"] = {"prompt_tokens": 129000, "completion_tokens": 2}
        report = self.report()
        self.assertAlmostEqual(report["rows"][0]["A"]["resources"]["estimated_cost"], 0.06003)
        self.assertIsNone(report["rows"][1]["A"]["resources"]["estimated_cost"])

    def test_terminal_gate_keeps_reference_unopened(self):
        self.ledger["records"]["Q01_A"]["status"] = "attempt_started"
        self.persist()
        original = Path.read_bytes
        seen_reference = []
        def guarded_read(path):
            if path == self.paths["reference"]:
                seen_reference.append(True)
                raise AssertionError("Reference read before inference completed")
            return original(path)
        with patch.object(Path, "read_bytes", guarded_read):
            with self.assertRaisesRegex(ValueError, "Inference not terminal"):
                analysis.score_experiment(*(self.paths[k] for k in ("manifest", "plan", "ledger", "reference")), self.directory / "out")
        self.assertFalse(seen_reference)
        self.assertFalse((self.directory / "out").exists())

    def test_missing_and_extra_cells_fail_closed(self):
        for operation in ("missing", "extra"):
            ledger = copy.deepcopy(self.ledger)
            if operation == "missing":
                del ledger["records"]["Q01_A"]
            else:
                ledger["records"]["Q99_A"] = ledger["records"]["Q01_A"]
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "Ledger cells differ"):
                analysis.validate_terminal_inputs(self.manifest, self.plan, ledger)

    def test_reference_and_manifest_hashes_checked_and_outputs_written(self):
        self.persist()
        report = analysis.score_experiment(*(self.paths[k] for k in ("manifest", "plan", "ledger", "reference")), self.directory / "out")
        self.assertEqual(report["arms"]["A"]["accuracy"], 1)
        self.assertTrue((self.directory / "out/comparison.json").is_file())
        text = (self.directory / "out/paired_results.txt").read_text()
        self.assertIn("Q01", text)
        self.assertIn("实际 A+B+C", text)
        self.paths["reference"].write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "reference source SHA256 mismatch"):
            analysis.score_experiment(*(self.paths[k] for k in ("manifest", "plan", "ledger", "reference")), self.directory / "changed")

    def test_reference_scene_qid_and_prompt_must_match_index(self):
        for key, altered in (("qid", 999), ("scene_id", "different"), ("prompt", "different")):
            annotations = copy.deepcopy(self.annotations)
            annotations[0][key] = altered
            with self.subTest(key=key), self.assertRaises(ValueError):
                analysis.analyze(self.manifest, self.plan, self.ledger, annotations)

    def test_driver_compact_canonical_plan_digest_integrates(self):
        import keyframe_experiment as driver
        self.persist()
        self.ledger["plan_sha256"] = driver.digest(self.plan)
        self.assertEqual(self.ledger["plan_sha256"], analysis._canonical_sha256(self.plan))
        self.write(self.paths["ledger"], self.ledger)
        report = analysis.score_experiment(*(self.paths[k] for k in ("manifest", "plan", "ledger", "reference")), self.directory / "out")
        self.assertEqual(report["question_count"], 3)

    def test_initial_valid_answer_kept_when_selection_invalid(self):
        self.ledger["records"]["Q01_A"]["selection_status"] = "invalid"
        self.ledger["records"]["Q01_C"].update(status="blocked_initial", api_called=False, answer=None, usage=None)
        report = self.report()
        self.assertTrue(report["rows"][0]["A"]["correct"])
        self.assertTrue(report["rows"][0]["B"]["correct"])
        self.assertFalse(report["rows"][0]["C"]["correct"])
        self.assertEqual(report["rows"][0]["A"]["selection_status"], "invalid")

    def test_no_network_or_config_access_in_analysis(self):
        self.persist()
        with patch.object(analysis.run, "load_config", side_effect=AssertionError("No credentials")), \
             patch("requests.sessions.Session.request", side_effect=AssertionError("No network")):
            report = analysis.score_experiment(*(self.paths[k] for k in ("manifest", "plan", "ledger", "reference")), self.directory / "out")
        self.assertEqual(report["question_count"], 3)

    def test_reference_fields_and_ambiguous_api_called_flags_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["cases"][0]["ref_captions"] = ["SECRET_REFERENCE"]
        with self.assertRaisesRegex(ValueError, "Reference fields present"):
            analysis.validate_terminal_inputs(manifest, self.plan, self.ledger)
        del self.ledger["records"]["Q01_A"]["api_called"]
        with self.assertRaisesRegex(ValueError, "api_called"):
            analysis.validate_terminal_inputs(self.manifest, self.plan, self.ledger)


if __name__ == "__main__":
    unittest.main()
