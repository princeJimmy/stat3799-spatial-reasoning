from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_word_gate as gate


def probe_inputs():
    text = 'How many chairs?'
    cell = dict(cell_id='dev_R_4386', qid=4386, question_type='object_counting',
                images=['frame'] * 32, prompt=text, prompt_sha256=gate.flow.inputs.digest(text.encode()),
                body_sha256={'numeric':'frozen'})
    row = dict(qid=4386, namespace='probe', protocol='numeric', request_body_sha256='frozen',
               answer='Two', usage={'prompt_tokens':8214}, finish_reason='stop',
               model=gate.flow.MODEL, system_fingerprint='fingerprint', http_status=200)
    prior = dict(passed=False, checks=dict(http_200=True, parsed=False, images_32=True, snapshot=True),
                 request_body_sha256='frozen', parsed_number=None)
    return cell, row, prior


def test_offline_reparse_and_unchanged_request():
    with patch.object(gate.flow.transport, 'run_cells', side_effect=AssertionError):
        r = gate.reparse(*probe_inputs())
    assert r['passed'] and r['rejudged_offline'] and r['new_api_requests'] == 0
    assert r['parsed_number'] == 2 and r['previous_parsed_number'] is None
    assert r['request_body_sha256'] == 'frozen'


def test_reject_receipt_mismatch():
    c, r, p = probe_inputs()
    with pytest.raises(ValueError):
        gate.reparse(c, dict(r, request_body_sha256='changed'), p)


def test_partial_pilot_stop_preserves_pending_and_zero():
    c, r, _ = probe_inputs()
    r.update(answer='0', status='ok')
    c2 = dict(c, cell_id='other')
    with patch.object(gate.flow.transport, 'get_response', side_effect=[r, None]), patch.object(
            gate.flow.transport, 'ledger_snapshot', return_value={}):
        result = gate.pricing_result([dict(c, arm='R'), dict(c2, arm='RL')], [], [], {'reason':'cost'})
    assert result['cells'][0]['value'] == 0
    assert result['terminal'] == 1 and result['received'] == 1 and not result['passed']
    assert result['pending'] == ['other']
