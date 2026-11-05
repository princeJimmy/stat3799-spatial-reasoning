"""Execute frozen sparse-marker plans with a separate budget for each model.

Only the ``run`` command reads .env or contacts a model. Input plans are supplied
by the offline renderer after OCR quality control and preregistration.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/sparse_v1'
CONDITIONS = ('S5_4', 'Q5_4')
NANO = 1_000_000_000
MODEL_CONFIG = {
    'gpt4o': dict(currency='USD', cap=4.50, input_price=2.50, output_price=10.00, attempts=7,
                  generation=dict(model='gpt-4o-2024-08-06', temperature=0, top_p=1, max_tokens=256, seed=0)),
    'qwen': dict(currency='CNY', cap=5.00, input_price=1.00, output_price=10.00, attempts=4,
                 generation=dict(model='qwen3-vl-plus', temperature=0, top_p=1,
                                 enable_thinking=False, max_tokens=256)),
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def now():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat(timespec='milliseconds')


def publish(path, value, replace=False):
    path = Path(path)
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError('Runtime output must stay in sparse_v1')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f'.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        with temp.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            temp.replace(path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def runner_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / '.runner.lock').open('a+') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('A sparse_v1 runner is already active') from None
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def require_preregistration():
    if subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT).strip() != b'main':
        raise RuntimeError('Run requires main')
    prefix = subprocess.check_output(['git', 'rev-parse', '--show-prefix'], cwd=ROOT).decode().strip()
    for name in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256'):
        path = OUT / name
        rel = prefix + path.relative_to(ROOT).as_posix()
        for ref in ('HEAD', 'origin/main'):
            if path.read_bytes() != subprocess.check_output(['git', 'show', f'{ref}:{rel}'], cwd=ROOT):
                raise RuntimeError(f'Preregistration is not committed and pushed: {name}')
    if (OUT / 'PREREGISTRATION.sha256').read_text().split()[0] != sha(OUT / 'PREREGISTRATION.md'):
        raise RuntimeError('Preregistration checksum changed')


def load_plan(path, model, stage):
    path = Path(path)
    if sha(path) != read(path.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Sparse request-plan checksum changed')
    plan = read(path)
    if plan['model'] != model or plan['stage'] != stage:
        raise ValueError('Unexpected sparse plan identity')
    for name, digest in plan['sources'].items():
        if sha(name) != digest:
            raise ValueError(f'Frozen source changed: {name}')
    expected = 10 if stage == 'pilot' else 1000
    cells = plan['cells']
    if len(cells) != expected or len({c['cell_id'] for c in cells}) != expected:
        raise ValueError('Sparse stage must contain 5 or 500 paired questions')
    for offset in range(0, len(cells), 2):
        a, b = cells[offset:offset + 2]
        if ((a['scene_id'], str(a['qid'])) != (b['scene_id'], str(b['qid']))
                or (a['config'], b['config']) != CONDITIONS):
            raise ValueError('Conditions must be adjacent and paired by question')
    for cell in cells:
        if {'obj_id', 'ref_captions'} & cell.keys():
            raise ValueError('Reference-bearing fields cannot enter inference plans')
        if cell['generation'] != MODEL_CONFIG[model]['generation'] or len(cell['images']) != 4:
            raise ValueError('Sparse inference must use the registered model and four frames')
        if cell['cell_sha256'] != canonical_sha({k: v for k, v in cell.items() if k != 'cell_sha256'}):
            raise ValueError('Frozen sparse cell changed')
        for image, digest in zip(cell['images'], cell['image_sha256'], strict=True):
            if sha(image) != digest:
                raise ValueError(f'Frozen sparse image changed: {image}')
    return plan


def api_configuration(model):
    """Read only literal .env entries, exclusively at live execution time."""
    values = {}
    for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
        name, sep, value = line.strip().removeprefix('export ').partition('=')
        if sep:
            values[name.strip()] = value.strip().strip('"\'')
    if model == 'gpt4o':
        key = values.get('OPENAI_API_KEY')
        endpoint = 'https://api.openai.com/v1/chat/completions'
    else:
        key = values.get('DASHSCOPE_API_KEY') or values.get('VLM_API_KEY')
        endpoint = values.get('VLM_API_URL', '')
        if endpoint and not endpoint.endswith('/chat/completions'):
            endpoint = endpoint.rstrip('/') + '/chat/completions'
        from urllib.parse import urlsplit
        parsed = urlsplit(endpoint)
        if parsed.scheme != 'https' or parsed.query or parsed.username or not (
                parsed.hostname == 'dashscope.aliyuncs.com' or
                (parsed.hostname or '').endswith('.cn-beijing.maas.aliyuncs.com')):
            raise ValueError('Unexpected Qwen Beijing endpoint')
    if not key:
        raise RuntimeError('Required API credential is missing from .env')
    return endpoint, key


def api_adapter(model):
    """Reuse the existing image builder, usage arithmetic and response parser."""
    spec = importlib.util.spec_from_file_location('_sparse_' + model, ROOT / 'gpt4o_v1_runner.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = MODEL_CONFIG[model]
    module.GENERATION = config['generation']
    module.INPUT_USD_PER_MILLION = config['input_price']
    module.OUTPUT_USD_PER_MILLION = config['output_price']
    return module


def body_bytes(adapter, model, cell):
    body = adapter.request_body(cell)
    if model == 'qwen':
        for item in body['messages'][0]['content']:
            if item['type'] == 'image_url':
                item['image_url'].pop('detail')
    return json.dumps(body, ensure_ascii=False).encode('utf-8')


class Ledger:
    def __init__(self, model, adapter):
        self.model, self.adapter = model, adapter
        self.root = OUT / 'runtime' / model
        self.config = MODEL_CONFIG[model]
        self.cap = round(self.config['cap'] * NANO)
        self.lock = threading.Condition()
        self.starts = {p.name: read(p) for p in (self.root / 'attempt_starts').glob('*.json')}
        self.attempts = {p.name: read(p) for p in (self.root / 'attempts').glob('*.json')}
        if not self.attempts.keys() <= self.starts.keys():
            raise RuntimeError('An attempt result has no start record')
        self.orphans = self.starts.keys() - self.attempts.keys()
        self.spent = sum(adapter.cost_nanos(a.get('usage')) or 0 for a in self.attempts.values())
        self.uncertain = sum(a['reserved_nanounits'] for name, a in self.starts.items()
                             if name in self.orphans or adapter.cost_nanos(self.attempts[name].get('usage')) is None)
        self.held, self.inflight = {}, {}
        self.reason = 'unknown_completion' if self.orphans else None

    @property
    def exposure(self):
        return self.spent + self.uncertain + sum(self.held.values()) + sum(self.inflight.values())

    def snapshot(self):
        return dict(updated_at=now(), model=self.model, currency=self.config['currency'],
                    input_per_million=self.config['input_price'], output_per_million=self.config['output_price'],
                    cap=self.cap / NANO, spent=self.spent / NANO, unknown_reserve=self.uncertain / NANO,
                    inflight_reserve=sum(self.inflight.values()) / NANO,
                    queued_reserve=sum(self.held.values()) / NANO, exposure=self.exposure / NANO,
                    attempts_started=len(self.starts), attempts_settled=len(self.attempts), stop_reason=self.reason)

    def save(self):
        publish(self.root / 'budget_ledger.json', self.snapshot(), replace=True)

    def hold(self, jobs):
        with self.lock:
            if self.reason or self.exposure + sum(j[2] for j in jobs) > self.cap:
                self.reason = self.reason or 'budget_stop'
                self.save()
                return False
            self.held.update((attempt_name(c, n), amount) for c, n, amount, _ in jobs)
            return True

    def admit(self, cell, number, amount, body, first):
        name = attempt_name(cell, number)
        with self.lock:
            if not first:
                self.lock.wait_for(lambda: self.reason or self.exposure + amount <= self.cap
                                   or not (self.held or self.inflight))
                if not self.reason and self.exposure + amount > self.cap:
                    self.reason = 'budget_stop'
            if self.reason or self.spent >= self.cap:
                self.reason = self.reason or 'budget_stop'
                self.held.pop(name, None)
                self.lock.notify_all()
                self.save()
                return None
            if first:
                assert self.held.pop(name) == amount
            start = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], stage=cell['stage'],
                         config=cell['config'], scene_id=cell['scene_id'], qid=cell['qid'], attempt=number,
                         started_at=now(), reserved_nanounits=amount, currency=self.config['currency'],
                         request_body_sha256=hashlib.sha256(body).hexdigest())
            publish(self.root / 'attempt_starts' / name, start)
            self.starts[name], self.inflight[name] = start, amount
            self.save()
            return start

    def settle(self, cell, number, record):
        with self.lock:
            name = attempt_name(cell, number)
            publish(self.root / 'attempts' / name, record)
            self.attempts[name] = record
            reserved = self.inflight.pop(name)
            cost = self.adapter.cost_nanos(record.get('usage'))
            if cost is None:
                self.uncertain += reserved
            else:
                self.spent += cost
            self.reason = self.reason or record.get('stop_reason')
            if self.spent >= self.cap or self.exposure > self.cap:
                self.reason = self.reason or 'budget_stop'
            self.save()
            self.lock.notify_all()


def attempt_name(cell, number):
    return f"{cell['cell_id']}_{number:02d}.json"


def finish(ledger, cell, record):
    result = dict(cell, **{key: record.get(key) for key in ('status', 'answer', 'model', 'system_fingerprint',
                    'usage', 'raw_response', 'response_json', 'http_status', 'latency_seconds', 'completed_at')})
    result.update(attempts=record['attempt'], raw_response_file='attempts/' + attempt_name(cell, record['attempt']))
    publish(ledger.root / 'responses' / f"{cell['cell_id']}.json", result)


def next_attempt(ledger, cell):
    path = ledger.root / 'responses' / f"{cell['cell_id']}.json"
    if path.exists():
        result = read(path)
        if result['cell_sha256'] != cell['cell_sha256'] or result['status'] not in ('ok', 'transport_failure'):
            raise ValueError('Saved response differs from the frozen cell')
        return None
    for number in range(1, ledger.config['attempts'] + 1):
        record = ledger.attempts.get(attempt_name(cell, number))
        if record is None:
            return number
        if record['cell_sha256'] != cell['cell_sha256']:
            raise ValueError('Saved attempt differs from the frozen cell')
        if record['status'] == 'ok' or not record['retry_allowed'] or number == ledger.config['attempts']:
            finish(ledger, cell, record)
            return None


def work(ledger, cell, number, amount, body, endpoint, secret, start):
    while start is not None:
        ledger.adapter.API = endpoint
        record = dict(start, **ledger.adapter.request(secret, body), completed_at=now())
        ledger.settle(cell, number, record)
        if record['status'] == 'ok' or not record['retry_allowed'] or number == ledger.config['attempts']:
            finish(ledger, cell, record)
            return
        with ledger.lock:
            if ledger.lock.wait_for(lambda: ledger.reason, timeout=2 ** (number - 1)):
                return
        number += 1
        start = ledger.admit(cell, number, amount, body, False)


def checkpoint(ledger, stage, cells):
    counts = Counter(read(ledger.root / 'responses' / f"{c['cell_id']}.json")['status']
                     if (ledger.root / 'responses' / f"{c['cell_id']}.json").exists() else 'pending' for c in cells)
    result = dict(model=ledger.model, stage=stage, counts=dict(counts), planned=len(cells),
                  complete=not counts['pending'], stop_reason=ledger.reason, budget=ledger.snapshot())
    publish(ledger.root / f'checkpoint_{stage}.json', result, replace=True)
    return result


def pilot_gate():
    """Assess only successful development responses before authorizing test calls."""
    stats = {}
    passed = True
    for model in MODEL_CONFIG:
        root = OUT / 'runtime' / model
        state = read(root / 'checkpoint_pilot.json')
        records = [read(path) for path in (root / 'responses').glob('*.json')]
        successful = [row for row in records if row.get('stage') == 'pilot' and row.get('status') == 'ok']
        adapter = api_adapter(model)
        complete = state['complete'] and state['counts'] == {'ok': 10}
        passed = passed and complete
        stats[model] = {}
        for condition in CONDITIONS:
            records = [row for row in successful if row['config'] == condition]
            stats[model][condition] = dict(
                successful=len(records),
                mean_prompt_tokens=sum(row['usage']['prompt_tokens'] for row in records) / len(records) if records else None,
                mean_completion_tokens=sum(row['usage']['completion_tokens'] for row in records) / len(records) if records else None,
                estimated_500_cost=500 * sum(adapter.cost_nanos(row['usage']) for row in records) / len(records) / NANO if records else None)
    gpt_costs = [stats['gpt4o'][name]['estimated_500_cost'] for name in CONDITIONS]
    estimate = sum(gpt_costs) if all(value is not None for value in gpt_costs) else None
    result = dict(eligible_for_test=passed and estimate is not None and estimate <= 4.,
                  estimated_openai_test_usd=estimate, openai_estimate_threshold_usd=4., conditions=stats)
    publish(OUT / 'pilot_gate.json', result)
    return result


def run(model, stage, path):
    with runner_lock():
        require_preregistration()
        plan = load_plan(path, model, stage)
        adapter = api_adapter(model)
        ledger = Ledger(model, adapter)
        if ledger.orphans:
            publish(ledger.root / 'interrupted_cells.json', [ledger.starts[k] for k in sorted(ledger.orphans)])
            raise RuntimeError('Unknown completion retained; resolve before new requests')
        if stage == 'test':
            gate = read(OUT / 'pilot_gate.json')
            if not gate['eligible_for_test']:
                raise RuntimeError('Pilot budget gate did not authorize tests')
        endpoint, secret = api_configuration(model)
        cells = plan['cells']
        plan_hash = sha(path)
        sidecar_hash = sha(Path(path).with_suffix('.sha256.json'))
        with ThreadPoolExecutor(max_workers=4) as pool:
            for offset in range(0, len(cells), 4):
                if sha(path) != plan_hash or sha(Path(path).with_suffix('.sha256.json')) != sidecar_hash:
                    raise ValueError('Frozen request plan changed during execution')
                for source, digest in plan['sources'].items():
                    if sha(source) != digest:
                        raise ValueError(f'Frozen source changed during execution: {source}')
                jobs = []
                for cell in cells[offset:offset + 4]:
                    number = next_attempt(ledger, cell)
                    if number is not None:
                        jobs.append((cell, number, adapter.reserve(cell), body_bytes(adapter, model, cell)))
                if not ledger.hold(jobs):
                    break
                futures = []
                for job in jobs:
                    start = ledger.admit(job[0], job[1], job[2], job[3], True)
                    futures.append(pool.submit(work, ledger, *job, endpoint, secret, start))
                for future in futures:
                    future.result()
                if offset % 40 == 0:
                    print(json.dumps(checkpoint(ledger, stage, cells)), flush=True)
        result = checkpoint(ledger, stage, cells)
        if ledger.reason == 'budget_stop':
            publish(ledger.root / f'PAUSE_NOTE_{stage}_{int(time.time())}.json', result)
        print(json.dumps(result), flush=True)
        return 0 if result['complete'] and not ledger.reason else 4


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', choices=MODEL_CONFIG)
    parser.add_argument('stage', choices=('pilot', 'test'))
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(run(args.model, args.stage, args.plan))
