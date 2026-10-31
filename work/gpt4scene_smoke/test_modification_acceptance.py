"""Synthetic, offline tests for modification acceptance (never model calls)."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, fields
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import modification_acceptance as acceptance
import count_scoring_v2 as scoring


def record(answer, *, status="ok", metadata=True, policy=True, changes=None):
    return {
        "answer": answer,
        "status": status,
        "parsed": {
            "selected_frame_ids": ["10", "20"],
            "metadata_valid": metadata,
            "policy_valid": policy,
            "metadata_issues": [] if metadata else ["synthetic_invalid_reason"],
            "policy_violations": [] if policy else ["synthetic_unsupported_removal"],
            "fields": {
                "unit": "objects", "anchor": "synthetic anchor",
                "scope": "synthetic scene", "global_note": "synthetic evidence",
                "global_frames": ["10", "20"], "changes": changes or [],
            },
        },
    }


def change(op="add", reason="new_visible", frames=("10", "20")):
    return {"op": op, "reason": reason, "frames": list(frames),
            "subject": "synthetic visible candidate", "evidence": "synthetic only"}


def resources(arm):
    scale = {"A": 1, "C": 2, "D": 3}[arm]
    return {"api_called": True, "prompt_tokens": 10 * scale,
            "completion_tokens": scale, "total_tokens": 11 * scale,
            "elapsed_seconds": float(scale), "estimated_cost": 0.01 * scale}


def scored_row(case_id, refs, a, c, d):
    row = {"case_id": case_id, "reference_answers": refs,
           "reference_info": scoring.reference_counts(refs)}
    for arm, value in (("A", a), ("C", c), ("D", d)):
        row[arm] = {"answer": value["answer"], "status": value["status"],
                    "correct": scoring.score_count(value["answer"], refs, value["status"])["correct"],
                    "resources": resources(arm)}
    return row


def rule(rule_id):
    return next(item for item in acceptance.RULES if item["id"] == rule_id)


class NoNetworkTest(unittest.TestCase):
    def setUp(self):
        # Fail loudly if a regression adds network access to these offline paths.
        guard = patch.object(socket.socket, "connect", side_effect=AssertionError("offline test used network"))
        guard.start()
        self.addCleanup(guard.stop)


class RuntimeBoundaryTests(NoNetworkTest):
    def test_runtime_object_is_immutable_and_has_no_label_or_identifier_fields(self):
        signals = acceptance.extract_signals(record("1"), record("2"), record("2"))
        forbidden = {"case_id", "qid", "sample_id", "scene_id", "reference_answers",
                     "reference_counts", "correct", "A_correct", "D_correct", "score"}
        self.assertFalse(forbidden & {field.name for field in fields(signals)})
        with self.assertRaises(FrozenInstanceError):
            signals.a_answer = "999"
        with self.assertRaises(TypeError):
            acceptance.select("policy", {**asdict(signals), "reference_answers": [2]})

    def test_changed_ids_references_and_correctness_do_not_change_any_selector(self):
        records = [record("2"), record("1"), record("1", changes=[change("exclude", "duplicate")])]
        original = acceptance.extract_signals(*records)
        contaminated = deepcopy(records)
        for item in contaminated:
            item.update(case_id="SYNTHETIC_DIFFERENT_ID", scene_id="different_scene",
                        reference_answers=["999"], reference_counts=[999], correct=False,
                        A_correct=False, D_correct=True, score=999)
            item["parsed"].update(reference_answers=["777"], correct=True, case_id="other")
        altered = acceptance.extract_signals(*contaminated)
        self.assertEqual(original, altered)
        for item in acceptance.RULES:
            self.assertEqual(acceptance.select(item["id"], original),
                             acceptance.select(item["id"], altered))

    def test_unknown_rule_is_rejected(self):
        with self.assertRaises(ValueError):
            acceptance.select("choose_using_reference", acceptance.extract_signals(record("1"), record("1"), record("1")))


class SelectorCounterexampleTests(NoNetworkTest):
    def test_compliant_wrong_decrease_is_not_mistaken_for_visual_validation(self):
        a, c = record("2"), record("1")
        d = record("1", changes=[change("exclude", "duplicate")])
        signals = acceptance.extract_signals(a, c, d)
        self.assertEqual(signals.direction, "decrease")
        for candidate in ("metadata", "policy", "metadata_policy", "agree_CD"):
            decision = acceptance.select(candidate, signals)
            self.assertEqual(decision["selected_from"], "D")
            result = acceptance.evaluate({"SYNTHETIC": decision},
                                         {"rows": [scored_row("SYNTHETIC", ["2"], a, c, d)]}, rule(candidate))
            self.assertEqual(result["stats"]["all20"]["damaged"], 1)
        self.assertEqual(acceptance.select("no_decrease_control", signals)["selected_from"], "A")

    def test_good_increase_with_bad_metadata_can_pass_policy_and_addition_gate(self):
        signals = acceptance.extract_signals(record("1"), record("2"),
                                             record("2", metadata=False, changes=[change()]))
        self.assertEqual(acceptance.select("metadata", signals)["selected_from"], "A")
        self.assertEqual(acceptance.select("metadata_policy", signals)["selected_from"], "A")
        for candidate in ("policy", "increase_new_visible"):
            self.assertEqual(acceptance.select(candidate, signals)["selected_from"], "D")

    def test_mixed_add_and_exclusion_can_support_net_increase(self):
        d = record("2", changes=[change(), change("exclude", "relation_mismatch")])
        signals = acceptance.extract_signals(record("1"), record("1"), d)
        self.assertEqual(signals.operations, ("add", "exclude"))
        self.assertEqual(acceptance.select("increase_new_visible", signals)["selected_from"], "D")

    def test_reinterpretation_without_an_add_is_not_new_visible_addition(self):
        signals = acceptance.extract_signals(record("1"), record("2"),
                                             record("2", changes=[change("reinterpret", "new_visible")]))
        self.assertFalse(signals.has_add_new_visible)
        self.assertEqual(acceptance.select("increase_new_visible", signals)["selected_from"], "A")

    def test_unknown_conversions_are_separate_from_numeric_direction(self):
        from_unknown = acceptance.extract_signals(record("UNKNOWN"), record("2"), record("2", changes=[change()]))
        self.assertEqual(from_unknown.direction, "from_unknown")
        self.assertEqual(acceptance.select("no_decrease_control", from_unknown)["selected_from"], "D")
        self.assertEqual(acceptance.select("increase_new_visible", from_unknown)["selected_from"], "A")
        to_unknown = acceptance.extract_signals(record("2"), record("UNKNOWN"), record("UNKNOWN"))
        self.assertEqual(to_unknown.direction, "to_unknown")
        self.assertEqual(acceptance.select("no_decrease_control", to_unknown)["selected_from"], "A")
        same_unknown = acceptance.extract_signals(record("UNKNOWN"), record("UNKNOWN"), record("UNKNOWN"))
        self.assertEqual(same_unknown.direction, "unchanged")
        self.assertFalse(acceptance.select("agree_CD", same_unknown)["accepted_change"])

    def test_c_agreement_can_accept_a_shared_wrong_answer(self):
        common = acceptance.extract_signals(record("2"), record("1"), record("1"))
        disagreement = acceptance.extract_signals(record("2"), record("2"), record("1"))
        self.assertEqual(acceptance.select("agree_CD", common)["selected_from"], "D")
        self.assertEqual(acceptance.select("agree_CD", disagreement)["selected_from"], "A")
        self.assertEqual(rule("agree_CD")["requires"], ["A", "C", "D"])

    def test_unusable_c_does_not_create_agreement(self):
        signals = acceptance.extract_signals(record("2"), record("1", status="http_error"), record("1"))
        self.assertFalse(signals.c_agrees_d)
        self.assertEqual(acceptance.select("agree_CD", signals)["selected_from"], "A")

    def test_always_d_failure_is_verbatim_not_implicit_initial_fallback(self):
        a, c = record("2"), record("2")
        d = record("2", status="http_error")
        signals = acceptance.extract_signals(a, c, d)
        self.assertEqual(signals.direction, "invalid_D")
        decision = acceptance.select("take_D", signals)
        self.assertEqual(decision["selected_from"], "D")
        self.assertEqual(decision["status"], "http_error")
        self.assertFalse(decision["accepted_change"])
        result = acceptance.evaluate({"FAILURE": decision},
                                     {"rows": [scored_row("FAILURE", ["2"], a, c, d)]}, rule("take_D"))
        stats = result["stats"]["all20"]
        self.assertEqual(stats["correct"], 0)
        self.assertEqual(stats["damaged"], 1)
        self.assertEqual(stats["harmful_revision_rate"], 1)
        self.assertEqual(stats["request_failure"], 1)
        for candidate in ("metadata", "policy", "agree_CD", "increase_new_visible"):
            self.assertEqual(acceptance.select(candidate, signals)["selected_from"], "A")


class EvaluationAccountingTests(NoNetworkTest):
    def test_unknown_invalid_and_unscorable_stay_in_full_denominator(self):
        specs = [("CORRECT", ["2"], "2", "2", "ok"),
                 ("UNKNOWN", ["2"], "UNKNOWN", "UNKNOWN", "ok"),
                 ("FAILED", ["2"], "2", "2", "http_error"),
                 ("NO_COUNT", ["many objects"], "1", "1", "ok")]
        rows, decisions = [], {}
        for key, refs, aa, dd, status in specs:
            a, c, d = record(aa), record(dd), record(dd, status=status)
            rows.append(scored_row(key, refs, a, c, d))
            decisions[key] = acceptance.select("take_D", acceptance.extract_signals(a, c, d))
        result = acceptance.evaluate(decisions, {"rows": rows}, rule("take_D"))
        self.assertEqual(result["stats"]["all20"]["denominator"], 4)
        self.assertEqual(result["stats"]["all20"]["correct"], 1)
        self.assertEqual(result["stats"]["all20"]["UNKNOWN"], 1)
        self.assertEqual(result["stats"]["unscorable"]["denominator"], 1)

    def test_conflicting_reference_stratum_is_retained(self):
        a, c, d = record("1"), record("2"), record("2")
        decision = acceptance.select("take_D", acceptance.extract_signals(a, c, d))
        result = acceptance.evaluate({"CONFLICT": decision},
                                     {"rows": [scored_row("CONFLICT", ["2", "3"], a, c, d)]}, rule("take_D"))
        self.assertEqual(result["stats"]["all20"]["denominator"], 1)
        self.assertEqual(result["stats"]["conflicting"]["correct"], 1)
        self.assertEqual(result["stats"]["consistent"]["denominator"], 0)

    def test_rejected_change_does_not_refund_d_and_agreement_also_charges_c(self):
        a, c, d = record("2"), record("2"), record("1", metadata=False, policy=False)
        comparison = {"rows": [scored_row("COST", ["2"], a, c, d)]}
        signals = acceptance.extract_signals(a, c, d)
        totals = {}
        for rid in ("keep_A", "metadata_policy", "agree_CD"):
            decision = acceptance.select(rid, signals)
            self.assertEqual(decision["selected_from"], "A")
            result = acceptance.evaluate({"COST": decision}, comparison, rule(rid))
            self.assertEqual(result["new_replay_api_calls"], 0)
            self.assertEqual(result["new_replay_cost"], 0)
            totals[rid] = result["metered_full_workflow_resources"]
        self.assertEqual(totals["keep_A"]["api_calls"], 1)
        self.assertEqual(totals["metadata_policy"]["api_calls"], 2)
        self.assertEqual(totals["agree_CD"]["api_calls"], 3)
        self.assertAlmostEqual(totals["metadata_policy"]["estimated_cost"], .04)
        self.assertAlmostEqual(totals["agree_CD"]["estimated_cost"], .06)

    def test_missing_metering_is_unknown_not_zero(self):
        rows = [resources("A"), resources("D")]
        rows[1]["estimated_cost"] = None
        total = acceptance.resources_sum(rows)
        self.assertIsNone(total["estimated_cost"])
        self.assertEqual(total["api_calls"], 2)


class HistoricalCoverageTests(NoNetworkTest):
    def test_missing_historical_d_cannot_be_filled_from_reference(self):
        manifest, ledger, comparison = {"cases": []}, {"records": {}}, {"rows": []}
        for case_id, _ in acceptance.FIXED_CASES:
            a, c, d = record("2"), record("1"), record("1", changes=[change("exclude", "duplicate")])
            manifest["cases"].append({"case_id": case_id, "sample_id": "synthetic:" + case_id,
                                       "scene_id": "synthetic_scene", "prompt": "SYNTHETIC_UNIT_TEST_ONLY"})
            for arm, value in (("A", a), ("C", c), ("D", d)):
                ledger["records"][case_id + "_" + arm] = value
            comparison["rows"].append(scored_row(case_id, ["2"], a, c, d))
        history = {"history_cases": []}
        for index in (1, 2):
            history["history_cases"].append({
                "development_case_id": "SYNTHETIC_HISTORY_" + str(index),
                "sample_id": "synthetic:history:" + str(index), "scene_id": "synthetic_history_scene",
                "question": "SYNTHETIC_UNIT_TEST_ONLY", "baseline": {"answer": "3", "source": {"path": "synthetic"}},
                "references": ["2"], "reference_counts_v2": {"counts": [2]}, "selected_frame_ids": None,
            })
        source = Path("/synthetic/custom_source")
        packet = acceptance.make_packet(manifest, ledger, comparison, history, source_dir=source)
        self.assertEqual(len(packet["fixed_cases"]), 7)
        self.assertEqual(packet["real_D_available"], 5)
        self.assertEqual(packet["missing_D_history_cases"], 2)
        self.assertEqual(packet["observed_beneficial_decrease_proposals"], 0)
        self.assertTrue(packet["no_reference_derived_proposals_created"])
        for item in packet["fixed_cases"][:5]:
            self.assertEqual(item["source"]["path"], str(source / "ledger.json"))
        for item in packet["fixed_cases"][5:]:
            self.assertIsNone(item["D_answer"])
            self.assertIsNone(item["change_declarations"])
            self.assertFalse(item["acceptance_replayable"])
            self.assertEqual(item["beneficial_decrease_preservation"], "unassessed_no_saved_proposal")
        # A future actual historical proposal must not silently reuse this
        # deliberately missing-D packet or be discarded to keep its old labels.
        history["history_cases"][0]["saved_D"] = {"answer": "2"}
        with self.assertRaises(ValueError):
            acceptance.make_packet(manifest, ledger, comparison, history, source_dir=source)
        history["history_cases"][0]["saved_D"] = None
        history["history_cases"][0]["actual_decrease_proposal"] = True
        with self.assertRaises(ValueError):
            acceptance.make_packet(manifest, ledger, comparison, history, source_dir=source)


class OfflineReplayIntegrationTests(NoNetworkTest):
    def test_decisions_and_unlabelled_features_are_persisted_before_reference_read(self):
        with TemporaryDirectory(prefix="synthetic_acceptance_replay_") as temp:
            source, out = Path(temp) / "source", Path(temp) / "out"
            manifest = {"cases": [], "scenes": {"synthetic_scene": {}}}
            ledger, comparison = {"records": {}}, {"rows": [], "scoring_version": scoring.SCORING_VERSION}
            for case_id, role in acceptance.FIXED_CASES:
                corrected = role == "corrected_undercount"
                a = record("1" if corrected else "2")
                d = record("2" if corrected else "1", changes=[change() if corrected else change("exclude", "duplicate")])
                c = record(d["answer"])
                manifest["cases"].append({"case_id": case_id, "sample_id": "synthetic:" + case_id,
                                           "scene_id": "synthetic_scene", "prompt": "SYNTHETIC_UNIT_TEST_ONLY"})
                for arm, value in (("A", a), ("C", c), ("D", d)):
                    ledger["records"][case_id + "_" + arm] = value
                comparison["rows"].append(scored_row(case_id, ["2"], a, c, d))
            history = {"history_cases": [{
                "development_case_id": "SYNTHETIC_HISTORY_" + str(index),
                "sample_id": "synthetic:history:" + str(index), "scene_id": "synthetic_history_scene",
                "question": "SYNTHETIC_UNIT_TEST_ONLY", "baseline": {"answer": "3", "source": {"path": "synthetic"}},
                "references": ["2"], "reference_counts_v2": {"counts": [2]}, "selected_frame_ids": None,
                "saved_D": None, "actual_decrease_proposal": False,
            } for index in (1, 2)]}
            acceptance.write(source / "inference_manifest.json", manifest)
            acceptance.write(source / "ledger.json", ledger)
            comparison["input_hashes"] = {
                "manifest_sha256": acceptance.sha(source / "inference_manifest.json"),
                "ledger_sha256": acceptance.sha(source / "ledger.json"),
            }
            acceptance.write(source / "comparison.json", comparison)
            acceptance.write(out / "development_history.json", history)
            real_read = acceptance.read
            comparison_reads = []

            def guarded_read(path):
                if Path(path) == source / "comparison.json":
                    comparison_reads.append(Path(path))
                    self.assertTrue((out / "decisions.json").is_file())
                    self.assertTrue((out / "runtime_features.json").is_file())
                    persisted = real_read(out / "decisions.json")
                    self.assertEqual(len(persisted["decisions"]), len(acceptance.RULES))
                    features = real_read(out / "runtime_features.json")
                    forbidden = {"references", "reference_answers", "reference_counts", "reference_info",
                                 "correct", "A_correct", "D_correct", "initial_correct", "score"}

                    def check_unlabelled(value):
                        if isinstance(value, dict):
                            self.assertFalse(forbidden & set(value))
                            for child in value.values():
                                check_unlabelled(child)
                        elif isinstance(value, list):
                            for child in value:
                                check_unlabelled(child)

                    check_unlabelled(features)
                return real_read(path)

            with patch.object(acceptance, "read", side_effect=guarded_read):
                result = acceptance.replay(source, out)
            self.assertEqual(len(comparison_reads), 1)
            actual_decision_hash = acceptance.sha(out / "decisions.json")
            self.assertEqual(real_read(out / "evaluation_labels.json")["decision_sha256_before_label_join"], actual_decision_hash)
            self.assertEqual(result["decision_sha256_before_label_join"], actual_decision_hash)
            self.assertEqual(result["new_api_calls"], 0)
            self.assertFalse(result["new_independent_test"])
            self.assertEqual(result["development_packet_summary"]["missing_D_history_cases"], 2)
            self.assertEqual(result["question_count"], 5)


if __name__ == "__main__":
    unittest.main()
