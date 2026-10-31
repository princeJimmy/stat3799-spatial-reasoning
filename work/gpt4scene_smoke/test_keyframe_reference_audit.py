import unittest
from keyframe_reference_audit import reference_number, audit


class ReferenceFormatTests(unittest.TestCase):
    def test_explicit_numbers_and_words_only(self):
        for text, expected in [("2 bookshelves",2),("two chairs",2),("0",0),("three black office chairs",3),
                               ("small",None),("2 or 4",None),("two on each of 2 sides",None)]:
            with self.subTest(text=text): self.assertEqual(reference_number(text), expected)

    def test_UNKNOWN_and_failures_stay_in_denominator_and_do_not_match(self):
        row={"case_id":"synthetic", "reference_answers":["2 boxes","small"],
             "A":{"status":"ok","answer":"2","correct":False},
             "B":{"status":"ok","answer":"UNKNOWN","correct":False},
             "C":{"status":"http_error","answer":"2","correct":False}}
        result=audit({"rows":[row]})
        self.assertEqual(result['arms']['A']['correct'],1)
        self.assertEqual(result['arms']['B']['correct'],0)
        self.assertEqual(result['arms']['C']['denominator'],1)
        self.assertEqual(result['arms']['C']['correct'],0)
        self.assertFalse(row['A']['correct'])

    def test_reference_disagreement_is_flagged_not_resolved(self):
        record={"status":"ok","answer":"2","correct":True}
        row={"case_id":"synthetic", "reference_answers":["2","4"],"A":record,"B":record,"C":record}
        result=audit({"rows":[row]})
        self.assertEqual(result['reference_number_conflicts'],['synthetic'])
        self.assertEqual(result['rows'][0]['allowed_reference_numbers'],[2,4])


if __name__ == '__main__': unittest.main()
