import base64
import hashlib
import json
from types import SimpleNamespace

from PIL import Image
import pytest

import gpt4o_v1_inputs as inputs
import gpt4o_v1_runner as runner


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'OUT', tmp_path)
    monkeypatch.setattr(runner, 'require_preregistration', lambda: None)
    monkeypatch.setattr(runner, 'api_key', lambda: 'test-only-secret')
    images = []
    for i in range(2):
        image = tmp_path / f'{i}.jpg'
        Image.new('RGB', (8, 8), 'red' if i else 'blue').save(image)
        images.append(str(image))
    cells = [dict(cell_id=f'pilot_{config}_scene0011_00_{i}', stage='pilot', config=config,
                  scene_id='scene0011_00', qid=i, prompt=f'How many chairs? {i}',
                  images=images, image_sha256=[inputs.sha(p) for p in images],
                  generation=runner.GENERATION.copy(), cell_sha256=f'{i}-{config}',
                  ref_captions=['not-for-the-request'])
             for i in range(5) for config in runner.CONDITIONS['pilot']]
    monkeypatch.setattr(inputs, 'prepare', lambda stage: {'cells': cells})
    return cells


def fake_response(prompt_tokens=100, model=runner.GENERATION['model'], fingerprint=None, echo=None):
    return SimpleNamespace(status_code=200, text=json.dumps(dict(
        model=model, system_fingerprint=fingerprint, usage=dict(prompt_tokens=prompt_tokens, completion_tokens=1),
        choices=[dict(message=dict(content='two'), finish_reason='stop')], echo=echo)))


def test_exact_images_prompt_and_order(sandbox):
    cell = sandbox[0]
    body = runner.request_body(cell)
    content = body['messages'][0]['content']
    assert content[-1] == {'type': 'text', 'text': cell['prompt']}
    for part, expected in zip(content[:-1], cell['images'], strict=True):
        assert part['image_url']['detail'] == 'high'
        url = part['image_url']['url']
        assert url.startswith('data:image/jpeg;base64,')
        assert base64.b64decode(url.split(',')[1]) == runner.Path(expected).read_bytes()
    assert 'not-for-the-request' not in json.dumps(body)
    assert all(body[k] == v for k, v in runner.GENERATION.items())


@pytest.mark.parametrize(('tokens', 'expected_status'), [(100, 0), (3000, 3)])
def test_pilot_budget_gate_and_resumption(sandbox, monkeypatch, tokens, expected_status):
    requests = []

    def post(url, *, data, headers, timeout, allow_redirects):
        assert url == runner.API and not allow_redirects
        requests.append(hashlib.sha256(data).hexdigest())
        assert headers['Authorization'] == 'Bearer test-only-secret'
        return fake_response(tokens, echo='test-only-secret')

    monkeypatch.setattr(runner.requests, 'post', post)
    assert runner.run('pilot') == expected_status
    assert runner.run('pilot') == expected_status
    assert len(requests) == 20
    stats = runner.read(runner.OUT / 'pilot_metrics.json')
    assert stats['eligible_for_test'] == (expected_status == 0)
    assert stats['estimated_test_usd'] == pytest.approx(2000 * (tokens * 2.5 + 10) / 1e6)
    assert stats['pilot_spent_usd'] == pytest.approx(20 * (tokens * 2.5 + 10) / 1e6)
    ledger = runner.read(runner.OUT / 'budget_ledger.json')
    assert ledger['input_usd_per_million'] == 2.5 and ledger['output_usd_per_million'] == 10
    for cell in sandbox:
        path = runner.response_path(cell)
        assert 'test-only-secret' not in path.read_text()
        response = runner.read(path)
        assert response['model'] == runner.GENERATION['model'] and response['system_fingerprint'] is None


def test_seven_failed_attempts_are_retained(sandbox, monkeypatch):
    cell = sandbox[0]
    ledger = runner.Ledger()
    amount = runner.reserve(cell)
    assert ledger.hold_wave([(cell, 1, amount)])
    monkeypatch.setattr(ledger.condition, 'wait_for', lambda predicate, timeout=None: predicate())
    monkeypatch.setattr(runner.requests, 'post', lambda *a, **kw: SimpleNamespace(status_code=503, text='{}'))
    body = json.dumps(runner.request_body(cell)).encode()
    runner.Wave(ledger, 'test-only-secret').work(0, cell, 1, amount, body)
    assert len(ledger.starts) == len(ledger.attempts) == 7
    assert ledger.uncertain == amount * 7
    assert runner.read(runner.response_path(cell))['status'] == 'transport_failure'
    assert runner.next_attempt(cell, runner.Ledger()) is None


def test_exact_model_is_required(monkeypatch):
    monkeypatch.setattr(runner.requests, 'post', lambda *a, **kw: fake_response(model='gpt-4o'))
    record = runner.request('test-only-secret', b'{}')
    assert record['status'] == 'transport_failure'
    assert record['stop_reason'] == 'model_snapshot_mismatch'
    assert record['usage']['prompt_tokens'] == 100


def test_uncertain_dispatch_stops_without_replay(sandbox, monkeypatch):
    cell = sandbox[0]
    amount = runner.reserve(cell)
    ledger = runner.Ledger()
    assert ledger.hold_wave([(cell, 1, amount)])
    ledger.admit(cell, 1, amount, 'test-digest', first_in_wave=True)

    def never():
        pytest.fail('Key should not be read when a prior dispatch is unresolved')

    monkeypatch.setattr(runner, 'api_key', never)
    with pytest.raises(RuntimeError, match='Unresolved dispatch'):
        runner.run('pilot')
    interruption, = runner.read(runner.OUT / 'interrupted_cells.json')
    assert interruption['status'] == 'unknown_completion' and interruption['cell_id'] == cell['cell_id']
    assert len(list((runner.OUT / 'attempt_starts').glob('*.json'))) == 1
    assert runner.read(runner.OUT / 'budget_ledger.json')['uncertain_reserve_usd'] == amount / runner.NANOS


def test_wave_budget_holds_whole_pair(sandbox):
    a, b = sandbox[:2]
    amount = runner.reserve(a)
    ledger = runner.Ledger()
    ledger.spent = runner.CAP - amount * 2 + 1
    assert not ledger.hold_wave([(a, 1, amount), (b, 1, amount)])
    assert ledger.reason == 'budget_stop' and not ledger.starts and not ledger.held
