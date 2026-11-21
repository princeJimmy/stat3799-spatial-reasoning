import pytest

import gpt4o_vsi_v1_scoring as science
import gpt4o_vsi_v1_word_parser as revised


NUM = 'object_counting'
MC = 'object_rel_distance'


@pytest.mark.parametrize(('raw', 'expected'), [
    ('Zero', 0), ('  Two  ', 2), ('Two chairs.', 2), ('THREE.\nchairs', 3),
    ('Nineteen.', 19), ('Twenty.', 20), ('TwEnTy-OnE', 21), ('eighty', 80),
    ('ninety-nine.', 99), ('\t2.50\tmeters', 2.5), ('.5', 0.5), ('2e2', 200),
])
def test_accepts_only_words_in_frozen_table_and_direct_numerals(raw, expected):
    assert revised.parsed(raw, NUM, 'numeric') == expected
    assert revised.inspect_answer({'answer': raw}, NUM) == dict(value=expected, category='ok')


@pytest.mark.parametrize(('raw', 'category'), [
    ('', 'unparseable'), ('N/A', 'unparseable'), ('none', 'unparseable'),
    ('one,', 'unparseable'), ('twofold', 'unparseable'), ('a dozen', 'unparseable'),
    ('infinite', 'unparseable'), ('NaN', 'unparseable'), ('inf', 'unparseable'),
    ('two point five', 'multiword_number'), ('twenty\tone', 'multiword_number'),
    ('one hundred', 'multiword_number'), ('one and a half', 'multiword_number'),
    ('10-12', 'range'), ('10 – 12 centimeters', 'range'), ('two to five', 'range'),
    ('between two and five', 'range'), ('twenty-one to twenty-four', 'range'),
])
def test_rejected_formats_have_distinct_pilot_flags(raw, category):
    assert revised.parsed(raw, NUM, 'numeric') is None
    assert revised.inspect_answer({'answer': raw}, NUM) == dict(value=None, category=category)


def test_flags_frozen_refusals_and_filters_before_numeric_parsing():
    for row in [{'answer': "I can't determine"}, {'answer': 'Two', 'refusal': 'blocked'},
                {'answer': 'Two', 'finish_reason': 'content_filter'}]:
        assert revised.inspect_answer(row, NUM) == dict(value=None, category='refusal')


def test_official_sensitivity_and_mc_are_unchanged():
    before = science.parsed
    options = ['A. desk', 'B. bed']
    with revised.extended_parser():
        assert science.parsed('Two', NUM, 'original') is None
        assert science.parsed('Two', NUM, 'numeric') == 2
        for text in ['B.', 'b', 'Two', 'C.', '\nB\nBed']:
            for protocol in ['original', 'numeric']:
                assert science.parsed(text, MC, protocol, options) == before(text, MC, protocol, options)
        with pytest.raises(ValueError):
            science.parsed('Two', NUM, 'typo')
    assert science.parsed is before


def test_prediction_seal_records_both_protocols_across_arms():
    arms = ['R_G32', 'M_N_32', 'R_G32+L', 'R_U32', 'R_U32+L']
    cells = [dict(qid=1, split='synthetic', scene_id='x', arm=a, cell_id=a,
                  question_type=NUM) for a in arms]
    responses = {a: dict(answer='Twenty-one.', status='ok', finish_reason='stop') for a in arms}
    with revised.extended_parser():
        rows = science.observations(cells, responses, 'numeric')
    assert [row['arm'] for row in rows] == arms
    assert all(row['parsed'] == {'numeric': 21, 'original': None} for row in rows)
