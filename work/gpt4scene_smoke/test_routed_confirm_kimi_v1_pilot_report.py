"""Exercise the stopped-pilot report using synthetic receipts and no references."""
import pytest

import routed_confirm_kimi_v1_pilot_report as report


def test_report_reconciles_probe_and_arms_and_fails_closed_on_tampering(tmp_path, monkeypatch):
    dev, probe = report.dev, report.probe
    monkeypatch.setattr(report, 'OUT', tmp_path)
    plan = {'cells': [], 'pilot': []}
    receipts = {}
    for n in range(10):
        uid = 'dev_' + str(n)
        cell = dict(cell_id=uid, qid=n, arm='R' if n < 6 else 'RL', question_type=dev.router.SIZE)
        plan['cells'].append(cell)
        plan['pilot'].append(uid)
        usage = dict(prompt_tokens=9000, completion_tokens=3)
        row = dict(status='ok', answer='2' if n else 'about 2', finish_reason='stop', usage=usage, attempts=1)
        receipts[uid] = row
        probe.put(tmp_path/'runtime/responses'/(uid+'.json'), row)
        probe.put(tmp_path/'runtime/attempt_starts'/(uid+'_1.json'), {'cell_id':uid})
        probe.put(tmp_path/'runtime/attempts'/(uid+'_1.json'), dict(cell_id=uid, attempt=1, usage=usage, uncertain_reserve_microcny=0, http_status=200))
    q = {'prompt_tokens':9000,'completion_tokens':1}
    known = round(probe.money(q)+10*probe.money(usage),8)
    checks={a:dict(status='pass') for a in 'abcd'}
    checks['a'].update(http_status=200, request_images=32, provider_image_tokens=8576, finish_reason='stop')
    checks['b'].update(parsed_final_answer='B')
    probe.put(tmp_path/'attempt.json', {'usage':q})
    probe.put(tmp_path/'MODEL_CHECK.json', {'passed':True,'checks':checks,'returned_model':'kimi-k2.5',
              'qid':2958,'usage':q,'probe_attempt_sha256':probe.sha(tmp_path/'attempt.json'),
              'budget':{'known_usage_cny':probe.money(q),'unknown_or_inflight_reserve_cny':0}})
    expense=dict(known_cny=known,unknown_reserve_cny=0,exposure_cny=known,attempts=11,automatic_retries=0)
    gate = dev.evaluate_pilot(plan['cells'],receipts,expense)
    probe.put(tmp_path/'PILOT.json',gate)
    monkeypatch.setattr(dev,'load',lambda:(plan,None))
    report.report()
    assert probe.read(tmp_path/'PRICING_COSTS.json')['input_tokens']==99000
    assert '1/10' in (tmp_path/'README.md').read_text() and '留出集调用为 0' in (tmp_path/'README.md').read_text()
    gate['received']=9
    probe.put(tmp_path/'PILOT.json',gate,mutable=True)
    with pytest.raises(ValueError,match='replay'):
        report.report()
