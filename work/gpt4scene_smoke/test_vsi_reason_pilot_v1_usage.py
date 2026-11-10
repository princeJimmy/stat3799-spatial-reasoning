import unittest
from vsi_reason_pilot_v1_usage import split


class UsageTests(unittest.TestCase):
    def test_actual_answer_only_text_schema(self):
        x=split({'completion_tokens':1081,'completion_tokens_details':{'reasoning_tokens':1076,'text_tokens':5}},True)
        self.assertEqual(x['reasoning_tokens'],1076);self.assertEqual(x['answer_tokens'],5)
        self.assertEqual(x['text_tokens_convention'],'answer_only')

    def test_documented_total_text_schema(self):
        x=split({'completion_tokens':1081,'completion_tokens_details':{'reasoning_tokens':1076,'text_tokens':1081}},True)
        self.assertEqual(x['answer_tokens'],5);self.assertEqual(x['text_tokens_convention'],'includes_reasoning')

    def test_missing_detail_is_not_guessed(self):
        self.assertIsNone(split({'completion_tokens':1000},True,'long chain')['reasoning_tokens'])
        self.assertEqual(split({'completion_tokens':5},False)['answer_tokens'],5)

    def test_invalid_split_rejected(self):
        x=split({'completion_tokens':10,'completion_tokens_details':{'reasoning_tokens':20}},True)
        self.assertIsNone(x['answer_tokens'])


if __name__=='__main__':unittest.main()
