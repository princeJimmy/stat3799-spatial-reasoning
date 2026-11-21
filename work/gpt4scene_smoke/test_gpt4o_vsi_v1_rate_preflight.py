from unittest.mock import patch

import gpt4o_vsi_v1_rate_preflight as prep


def test_snapshot_denominators_preserve_refusal_without_counting_numeric_text_in_it():
    cells = [dict(cell_id=str(i), question_type=prep.flow.AREA, arm='R') for i in range(5)]
    replies = [dict(status='ok', answer='Two', finish_reason='stop'),
               dict(status='ok', answer="I can't estimate, maybe 20", finish_reason='stop'),
               dict(status='ok', answer='blue', finish_reason='stop'),
               dict(status='transport_failure'), None]
    with patch.object(prep.flow.transport, 'get_response', side_effect=replies):
        result = prep.answered_groups(cells)
    group, = result['groups']
    assert (group['planned'], group['received'], group['positive_area']) == (5, 3, 1)
    assert (group['refused'], group['other_unparseable'], group['transport_failure']) == (1, 1, 1)
    assert [x['cell_id'] for x in result['exceptional_answers']] == ['1','2']
