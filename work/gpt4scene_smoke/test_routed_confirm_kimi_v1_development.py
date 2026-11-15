from unittest.mock import patch
import pytest

import routed_confirm_kimi_v1_development as dev


def test_ten_disjoint_questions_with_paired_membership_in_calibration():
    fake=[dict(id=n,question_type=dev.router.ROOM) for n in range(14)]
    fake.extend(dict(id=50+n,question_type=dev.router.SIZE) for n in range(108))
    p=dev.choose_pilot(fake)
    assert p==dev.choose_pilot(list(reversed(fake)))
    assert len(p)==len({idx for idx,_ in p})==10
    assert [arm for _,arm in p]==['R']*6+['RL']*4
    assert all(idx<14 for idx,_ in p[:2]) and all(idx>=50 for idx,_ in p[2:])


def trial():
    cells=[dict(cell_id=str(j),arm='R' if j<6 else 'RL',question_type=dev.router.SIZE) for j in range(10)]
    records={c['cell_id']:dict(status='ok',answer='40',finish_reason='stop',
             usage=dict(prompt_tokens=6000 if c['arm']=='R' else 8000,completion_tokens=10)) for c in cells}
    return cells,records


def test_projection_uses_measured_cost_by_arm_and_no_double_charge():
    cells,records=trial()
    p=dev.evaluate_pilot(cells,records,{'exposure_cny':.5})
    assert p['received']==10 and p['parse_failure_rate']==0 and p['passed']
    assert p['remaining_calibration_cells']=={'R':116,'RL':104}
    assert p['total_cny_if_lists_disabled']==pytest.approx(.5+502*.02421+104*.03221)
    assert p['total_cny_if_lists_enabled']==pytest.approx(p['total_cny_if_lists_disabled']+145*.03221)
    for r in records.values():r['usage']['prompt_tokens']=30000
    assert dev.evaluate_pilot(cells,records,{'exposure_cny':.5})['stop_reasons']==['price_gate']


def test_transport_and_parse_denominators_are_distinct():
    cells,records=trial()
    for n in ('0','8'):records[n]={'status':'transport_failure'}
    p=dev.evaluate_pilot(cells,records,{'exposure_cny':.2})
    assert p['received']==8 and p['terminal_transport_failures']==2 and p['passed']
    records['1']['answer']='I estimate 40 centimeters'
    records['2']['finish_reason']='length'
    assert dev.evaluate_pilot(cells,records,{'exposure_cny':.2})['parse_failure_rate']==.25
    records['3']={'status':'transport_failure'}
    p=dev.evaluate_pilot(cells,records,{'exposure_cny':.2})
    assert p['stop_reasons']==['parse_gate','terminal_transport_gate']
    for n in range(6,10):records[str(n)]={'status':'transport_failure'}
    p=dev.evaluate_pilot(cells,records,{'exposure_cny':.2})
    assert p['total_cny_if_lists_enabled'] is None and 'price_gate' in p['stop_reasons']


def test_refuses_calibration_launch_after_failed_gate(tmp_path,monkeypatch):
    monkeypatch.setattr(dev,'OUT',tmp_path)
    dev.k.put(tmp_path/'PILOT.json',dict(passed=False))
    with patch.object(dev,'load',return_value=({},None)),patch.object(dev.subprocess,'Popen') as process:
        with pytest.raises(ValueError,match='Pricing gate'):
            dev.launch('calibration')
        process.assert_not_called()
