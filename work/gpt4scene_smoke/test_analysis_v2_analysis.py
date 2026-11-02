"""Synthetic offline checks for the new analysis, without model access."""

import contextlib
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np

import analysis_v2_analysis as analysis


def official_helpers():
    # Execute the supplied helper source without producing an old-tree pyc file.
    module = types.ModuleType("synthetic_official_helper")
    path = analysis.UPSTREAM / "helper.py"
    exec(compile(path.read_text(), str(path), "exec"), module.__dict__)
    return module.clean_answer, module.answer_match


class AnalysisV2(unittest.TestCase):
    @contextlib.contextmanager
    def loader_fixture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out, base, final = root / "analysis_v2", root / "baseline", root / "baseline/final"
            (out / "responses").mkdir(parents=True)
            final.mkdir(parents=True)

            def save(path, value):
                path.write_text(json.dumps(value))

            prereg = out / "prereg.md"
            prereg.write_text("synthetic frozen protocol")
            cases = [dict(scene_id="s", qid=i, obj_id=0, prompt="How many chairs?", ref_captions=["3"]) for i in range(2)]
            split = base / "eval_set.json"
            save(split, cases)
            baseline_scores = final / "scores_P.json"
            save(baseline_scores, {"rows": [dict(case, status="ok", answer="3") for case in cases]})
            provenance = out / "input_provenance.json"
            save(provenance, {"schema_version": 1, "files": {str(baseline_scores): analysis.sha(baseline_scores)}, "comparison_inputs": {"no_bev": [str(baseline_scores)]}})
            cells = [dict(scene_id="s", qid=i, stage="test", config="no_bev", cell_id=f"test_no_bev_s_{i}", cell_sha256=f"synthetic_{i}") for i in range(2)]
            plan = dict(cells=cells, split_file=str(split), split_sha256=analysis.sha(split), prereg_file=str(prereg), prereg_sha256=analysis.sha(prereg), source_sha256={str(provenance): analysis.sha(provenance)})
            plan_path = out / "test_request_plan.json"
            save(plan_path, plan)
            save(plan_path.with_suffix(".sha256.json"), {"sha256": analysis.sha(plan_path)})
            responses = [dict(cells[0], status="ok", answer="3", reasoning_content="unscored reasoning"), dict(cells[1], status="transport_failure", answer="")]
            for response in responses:
                save(out / "responses" / (response["cell_id"] + ".json"), response)
            with patch.multiple(analysis, OUT=out, BASE=base, FINALBASE=final), patch.dict(analysis.COMPARISONS, no_bev=dict(stage="test", plan="test_request_plan.json", expected_n=2)):
                yield out, split, responses, save

    def test_corrected_em_is_additional_and_preserves_official_prediction_path(self):
        clean, match = official_helpers()
        rows = [
            dict(scene_id="s", qid=1, answer="3", ref_captions=["3"]),
            dict(scene_id="s", qid=2, answer="chair", ref_captions=["a chair"]),
            dict(scene_id="s", qid=3, answer="tv.", ref_captions=["TV"]),
            dict(scene_id="s", qid=4, answer="", ref_captions=[""]),
        ]
        scored = analysis.score_binary(rows, clean, match)
        self.assertEqual([row["EM1"] for row in scored], [0, 0, 1, 0])
        self.assertEqual([row["EM1_refined"] for row in scored], [0, 1, 1, 0])
        self.assertEqual([row["EM1_corrected"] for row in scored], [1, 1, 1, 0])
        self.assertEqual([row["strict_em"] for row in scored], [1, 1, 1, 0])
        self.assertNotIn("EM1", rows[0])
        self.assertEqual(analysis.prediction_clean("tv.", clean), "TV")

    def test_reasoning_is_excluded_and_empty_final_answer_is_retained(self):
        case = dict(scene_id="s", qid=1, prompt="What color is the chair?", ref_captions=["blue"])
        response = dict(status="ok", answer="", reasoning_content="The correct answer is blue.", usage={"prompt_tokens": 0})
        row = analysis.analysis_row(case, response, "synthetic.json")
        self.assertEqual(row["answer"], "")
        self.assertNotIn("reasoning_content", row)
        clean, match = official_helpers()
        self.assertEqual(analysis.score_binary([row], clean, match)[0]["strict_em"], 0)
        self.assertEqual(analysis.usage_summary([row])["average_input_tokens"], 0.)

    def test_intersection_uses_scene_and_string_qid_and_rejects_duplicates(self):
        old = [dict(scene_id="a", qid=2), dict(scene_id="b", qid=2), dict(scene_id="a", qid=1)]
        new = [dict(scene_id="a", qid="2"), dict(scene_id="b", qid="3")]
        paired_old, paired_new = analysis.align_rows(old, new)
        self.assertEqual([analysis.row_key(row) for row in paired_old], [("a", "2")])
        self.assertEqual([analysis.row_key(row) for row in paired_new], [("a", "2")])
        with self.assertRaises(ValueError):
            analysis.align_rows(old + [old[0]], new)

    def test_exact_mcnemar_direction_counts_and_no_discordance(self):
        old = [dict(scene_id="s", qid=i, strict_em=0) for i in range(4)]
        new = [dict(scene_id="s", qid=i, strict_em=1) for i in range(4)]
        result = analysis.paired_binary(old, new, "strict_em")
        self.assertEqual(result["new_only_correct"], 4)
        self.assertEqual(result["baseline_only_correct"], 0)
        self.assertEqual(result["delta"], 1.)
        self.assertEqual(result["mcnemar_exact_two_sided_p"], .125)
        same = analysis.paired_binary(old, old, "strict_em")
        self.assertEqual(same["mcnemar_exact_two_sided_p"], 1.)
        with self.assertRaises(ValueError):
            analysis.paired_binary(old, list(reversed(new)), "strict_em")

    def test_shared_resamples_preserve_zero_delta_and_constant_paired_delta(self):
        indices = analysis.resample_indices(5)
        self.assertEqual(indices.shape, (1000, 5))
        np.testing.assert_array_equal(indices, np.random.default_rng(0).integers(0, 5, size=(1000, 5)))
        old = np.array([0., 1., 0., 1., 1.])
        same = analysis.paired_scalar_bootstrap(old, old, indices)
        self.assertEqual(same["delta"], [0., 0.])
        shifted = analysis.paired_scalar_bootstrap(old, old + 2, indices)
        np.testing.assert_allclose(shifted["delta"], [2., 2.])

    def test_loader_excludes_linkage_failure_with_explicit_paired_denominators(self):
        with self.loader_fixture():
            old, new, denominator, failures = analysis.load_comparison("no_bev")
            self.assertEqual(len(old), 1)
            self.assertEqual(len(new), 1)
            self.assertEqual(denominator["planned_n"], 2)
            self.assertEqual(denominator["baseline_successful_n"], 2)
            self.assertEqual(denominator["common_successful_n"], 1)
            self.assertEqual(denominator["new_status_counts"]["transport_failure"], 1)
            self.assertEqual(denominator["planned_by_type"], {"计数": 2})
            self.assertEqual(len(failures), 1)
            self.assertNotIn("reasoning_content", new[0])
            self.assertEqual(denominator["input_provenance_validation"]["files_verified"], 1)

    def test_loader_rejects_changed_references_and_wrong_cell_fingerprint(self):
        with self.loader_fixture() as (out, split, responses, save):
            changed = analysis.read(split)
            changed[0]["ref_captions"] = ["changed reference, same question ID"]
            save(split, changed)
            with self.assertRaisesRegex(ValueError, "split path or hash"):
                analysis.load_comparison("no_bev")
        with self.loader_fixture() as (out, _, responses, save):
            bad = dict(responses[0], cell_sha256="wrong request fingerprint")
            save(out / "responses" / (bad["cell_id"] + ".json"), bad)
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                analysis.load_comparison("no_bev")

    def test_loader_rejects_changed_provenance_or_cached_baseline(self):
        with self.loader_fixture() as (out, _, _, save):
            provenance = out / "input_provenance.json"
            changed = analysis.read(provenance)
            changed["files"] = {}
            save(provenance, changed)
            with self.assertRaisesRegex(ValueError, "provenance is missing or differs"):
                analysis.load_comparison("no_bev")
        with self.loader_fixture() as (out, _, _, save):
            provenance = analysis.read(out / "input_provenance.json")
            baseline_scores = Path(next(iter(provenance["files"])))
            changed = analysis.read(baseline_scores)
            changed["rows"][0]["answer"] = "changed cached baseline"
            save(baseline_scores, changed)
            with self.assertRaisesRegex(ValueError, "Frozen input provenance mismatch"):
                analysis.load_comparison("no_bev")


if __name__ == "__main__":
    unittest.main()
