from collections import Counter
from unittest.mock import patch

import pytest

import routed_confirm_kimi_v1_revised as r


@pytest.mark.parametrize(('raw','value'),[
    ('  20\n\nExplanation',20),('\t40\tcm',40),('12.5',12.5),('-.5',-.5),
    ('10-12 meters',None),('10 – 12',None),('10 to 12',None),('about 40',None),('',None),
    ('NaN',None),('1e-2',.01),
])
def test_numeric_policy(raw,value):
    assert r.parsed(raw,r.old.router.SIZE)==value


def test_sensitivity_preserves_historical_newline_result():
    assert r.parsed('40\n\n(Note: explanation',r.old.router.SIZE,original=True) is None
    assert r.parsed('40 cm',r.old.router.SIZE,original=True)==40


def test_prompt_is_one_exact_suffix_and_same_bytes_in_order():
    c=dict(cell_id='example',cell_sha256='old',prompt='list\n\nask',prompt_sha256=r.old.digest('list\n\nask'),
           images=list(range(32)),image_sha256=[str(i) for i in range(32)],reserved_cost_microcny=150000)
    new=r.amend_cell(c,'development')
    assert new['prompt'].encode()==c['prompt'].encode()+b'\nAnswer with a single number only. Do not include units, ranges, or any explanation.'
    assert new['images']==c['images'] and new['image_sha256']==c['image_sha256']
    assert new['cell_sha256']!=c['cell_sha256']
    assert new['reserved_cost_microcny']>c['reserved_cost_microcny']


def sample():
    cells=[dict(cell_id=str(n),qid=n,arm='R' if n<6 else 'RL',question_type=r.old.router.SIZE) for n in range(10)]
    records={c['cell_id']:dict(status='ok',answer='40\n\nEstimated',attempts=1,
             finish_reason='stop',usage=dict(prompt_tokens=8000,completion_tokens=3)) for c in cells}
    return cells,records


def test_amended_gate_counts_received_union_and_independent_lost_cells():
    cells,records=sample()
    records['0']['answer']='10-12'
    records['0']['finish_reason']='length'
    for n in ('1','2'):records[n]=dict(status='transport_failure',attempts=4)
    gate=r.pilot_report(cells,records,{'exposure_cny':2.0})
    assert gate['passed'] and gate['invalid_or_truncated']==1 and gate['terminal_transport_failures']==2
    assert gate['legacy_invalid_or_truncated']==8 and gate['received']==8
    records['3']['finish_reason']='length'
    assert r.pilot_report(cells,records,{'exposure_cny':2.0})['stop_reasons']==['parse']
    records['4']=dict(status='transport_failure',attempts=4)
    assert r.pilot_report(cells,records,{'exposure_cny':38.0})['stop_reasons']==['parse','transport','price']


def test_uses_registered_transport_options_without_modifying_payload():
    payload=b'fixture'
    with patch('requests.Session.post') as method:
        with r.Session300() as session:
            session.post('https://example.invalid',data=payload,timeout=(20,180))
    method.assert_called_once_with('https://example.invalid',data=payload,timeout=(20,300))
