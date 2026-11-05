import json
from pathlib import Path

from PIL import Image
import pytest

import sparse_v1_runtime as runtime


def make_plan(root, model='gpt4o'):
    images = []
    for index in range(4):
        path = root / f'{index}.jpg'
        Image.new('RGB', (512, 384), 'grey').save(path)
        images.append(str(path))
    cells = []
    for qid in range(5):
        for condition in runtime.CONDITIONS:
            cell = dict(cell_id=f'pilot_{condition}_{qid}', stage='pilot', config=condition,
                        scene_id='scene0000_00', qid=qid, prompt='How many chairs?', images=images,
                        image_sha256=[runtime.sha(path) for path in images], generation=runtime.MODEL_CONFIG[model]['generation'])
            cell['cell_sha256'] = runtime.canonical_sha(cell)
            cells.append(cell)
    path = root / f'{model}_plan.json'
    runtime.publish(path, dict(model=model, stage='pilot', cells=cells, sources={}))
    runtime.publish(path.with_suffix('.sha256.json'), {'sha256': runtime.sha(path)})
    return path, cells


def response(usage=None):
    return dict(status='ok', answer='two', model='gpt-4o-2024-08-06', system_fingerprint='fake',
                usage=usage or dict(prompt_tokens=100, completion_tokens=1, total_tokens=101),
                raw_response='fake reply', response_json={}, http_status=200, latency_seconds=.01,
                retry_allowed=False)


def test_fake_pilot_resume_does_not_dispatch_existing_results(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    plan, _ = make_plan(tmp_path)
    adapter = runtime.api_adapter('gpt4o')
    calls = []
    def request(secret, body):
        calls.append(json.loads(body))
        return response()
    adapter.request = request
    monkeypatch.setattr(runtime, 'api_adapter', lambda model: adapter)
    monkeypatch.setattr(runtime, 'require_preregistration', lambda: None)
    monkeypatch.setattr(runtime, 'api_configuration', lambda model: ('https://example.invalid', 'fake'))
    assert runtime.run('gpt4o', 'pilot', plan) == 0
    assert runtime.run('gpt4o', 'pilot', plan) == 0
    assert len(calls) == 10
    for body in calls:
        assert body['messages'][0]['content'][-1] == {'type': 'text', 'text': 'How many chairs?'}
        assert len(body['messages'][0]['content']) == 5
    record = runtime.read(tmp_path / 'runtime/gpt4o/budget_ledger.json')
    assert record['spent'] == pytest.approx(.0026)
    assert record['currency'] == 'USD'


def test_model_prices_and_caps_are_independent(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    for model, cap, currency in [('gpt4o', 4.50, 'USD'), ('qwen', 5., 'CNY')]:
        ledger = runtime.Ledger(model, runtime.api_adapter(model))
        assert ledger.cap == cap * runtime.NANO
        assert ledger.snapshot()['currency'] == currency
    assert runtime.api_adapter('gpt4o').cost_nanos({'prompt_tokens': 1000000, 'completion_tokens': 0}) == 2500000000
    assert runtime.api_adapter('qwen').cost_nanos({'prompt_tokens': 1000000, 'completion_tokens': 0}) == 1000000000


def test_budget_holds_entire_paired_wave(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    _, cells = make_plan(tmp_path)
    ledger = runtime.Ledger('gpt4o', runtime.api_adapter('gpt4o'))
    jobs = [(cell, 1, 2 * runtime.NANO, b'fake') for cell in cells[:4]]
    assert not ledger.hold(jobs)
    assert ledger.reason == 'budget_stop'
    assert not list((ledger.root / 'attempt_starts').glob('*.json'))


def test_qwen_removes_detail_without_changing_image_order(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    _, cells = make_plan(tmp_path, 'qwen')
    body = json.loads(runtime.body_bytes(runtime.api_adapter('qwen'), 'qwen', cells[0]))
    assert body['model'] == 'qwen3-vl-plus'
    assert body['enable_thinking'] is False
    assert 'seed' not in body
    assert all('detail' not in item['image_url'] for item in body['messages'][0]['content'][:-1])


def test_changed_plan_or_image_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    path, cells = make_plan(tmp_path)
    Path(cells[0]['images'][0]).write_bytes(b'changed')
    with pytest.raises(ValueError, match='Frozen sparse image changed'):
        runtime.load_plan(path, 'gpt4o', 'pilot')


def test_orphan_keeps_full_budget_reservation(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    _, cells = make_plan(tmp_path)
    adapter = runtime.api_adapter('gpt4o')
    ledger = runtime.Ledger('gpt4o', adapter)
    cell = cells[0]
    amount = adapter.reserve(cell)
    body = runtime.body_bytes(adapter, 'gpt4o', cell)
    assert ledger.hold([(cell, 1, amount, body)])
    ledger.admit(cell, 1, amount, body, True)
    resumed = runtime.Ledger('gpt4o', adapter)
    assert len(resumed.orphans) == 1
    assert resumed.reason == 'unknown_completion'
    assert resumed.uncertain == amount


def test_pilot_gate_uses_measured_usage_and_rejects_over_four_dollars(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, 'OUT', tmp_path)
    for model in runtime.MODEL_CONFIG:
        root = tmp_path / 'runtime' / model
        runtime.publish(root / 'checkpoint_pilot.json', {'complete': True, 'counts': {'ok': 10}})
        for index in range(10):
            row = dict(stage='pilot', config=runtime.CONDITIONS[index % 2], status='ok',
                       usage=dict(prompt_tokens=3000, completion_tokens=1))
            runtime.publish(root / 'responses' / f'{index}.json', row)
    result = runtime.pilot_gate()
    assert result['estimated_openai_test_usd'] == pytest.approx(7.51)
    assert result['eligible_for_test'] is False
