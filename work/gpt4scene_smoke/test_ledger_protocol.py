import json
import unittest

import ledger_protocol as lp

IDS = ["10", "20", "30", "40", "50", "60", "70", "80"]


def ledger(n, answer=None, rejected=None, **extra):
    obj = {"target": "chairs at table",
           "instances": [{"id": f"I{i+1}", "desc": f"chair {i+1}", "frames": ["10", "20"]} for i in range(n)],
           "rejected": rejected or [], "answer": str(n) if answer is None else answer}
    obj.update(extra)
    return obj


class LedgerTests(unittest.TestCase):
    def test_count_derived_from_ledger(self):
        r = lp.audit_ledger(ledger(3), "2", IDS)
        self.assertEqual(r["answer"], "3")
        self.assertTrue(r["metadata_valid"])
        self.assertEqual(r["numeric_direction"], "increase")
        self.assertEqual(r["multi_frame_instances"], 3)
        self.assertFalse(r["visual_truth_verified"])

    def test_declared_mismatch_uses_ledger_and_is_flagged(self):
        r = lp.audit_ledger(ledger(2, answer="4"), "4", IDS)
        self.assertEqual(r["answer"], "2")
        self.assertTrue(r["declared_ledger_mismatch"])
        self.assertFalse(r["metadata_valid"])
        self.assertFalse(r["fallback_applied"])

    def test_unknown_is_kept(self):
        r = lp.audit_ledger(ledger(0, answer="UNKNOWN"), "3", IDS)
        self.assertEqual(r["answer"], "UNKNOWN")
        self.assertEqual(r["numeric_direction"], "to_unknown")

    def test_repeated_id_counted_once(self):
        obj = ledger(2)
        obj["instances"].append(dict(obj["instances"][0]))
        obj["answer"] = "3"
        r = lp.audit_ledger(obj, "3", IDS)
        self.assertEqual(r["ledger_count"], 2)
        self.assertIn("instances[2].id:repeated_instance_id", r["metadata_issues"])

    def test_duplicate_rejection_must_point_to_listed_instance(self):
        good = lp.audit_ledger(ledger(1, rejected=[{"desc": "same chair", "why": "duplicate_of:I1", "frames": ["30"]}]), "2", IDS)
        self.assertEqual(good["duplicate_rejections"], 1)
        self.assertTrue(good["metadata_valid"])
        self.assertEqual(good["numeric_direction"], "decrease")
        bad = lp.audit_ledger(ledger(1, rejected=[{"desc": "x", "why": "duplicate_of:I9", "frames": ["30"]}]), "1", IDS)
        self.assertIn("rejected[0].why:duplicate_of_unknown_instance", bad["metadata_issues"])

    def test_bad_frames_and_reasons_flagged(self):
        obj = ledger(1, rejected=[{"desc": "x", "why": "looks_off", "frames": ["99"]}])
        obj["instances"][0]["frames"] = ["99"]
        r = lp.audit_ledger(obj, "1", IDS)
        self.assertIn("instances[0].frames:frame_id_not_in_montage", r["metadata_issues"])
        self.assertIn("rejected[0].why:invalid_reason", r["metadata_issues"])
        self.assertEqual(r["answer"], "1")

    def test_invalid_outputs_raise(self):
        with self.assertRaises(ValueError):
            lp.parse_ledger("not json", "1", IDS)
        with self.assertRaises(ValueError):
            lp.audit_ledger({"answer": "2", "instances": "two"}, "1", IDS)
        with self.assertRaises(ValueError):
            lp.audit_ledger({"instances": []}, "1", IDS)

    def test_code_fence_and_unknown_initial(self):
        r = lp.parse_ledger("```json\n" + json.dumps(ledger(2)) + "\n```", "UNKNOWN", IDS)
        self.assertEqual(r["answer"], "2")
        self.assertEqual(r["numeric_direction"], "from_unknown")

    def test_instruction_has_required_contract(self):
        for phrase in ("instance ledger", "duplicate_of:I", "answer MUST equal", "NOT new viewpoints"):
            self.assertIn(phrase, lp.LEDGER_INSTRUCTION)


if __name__ == "__main__":
    unittest.main()
