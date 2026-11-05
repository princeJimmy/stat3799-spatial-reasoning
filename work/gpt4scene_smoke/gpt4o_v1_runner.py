"""Run preregistered GPT-4o calls from frozen answer-free plans."""

import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import fcntl
from functools import lru_cache
import hashlib
from io import BytesIO
from itertools import groupby
import json
import math
import os
from pathlib import Path
import re
from statistics import mean
import subprocess
from tempfile import NamedTemporaryFile
import threading
import time
from zoneinfo import ZoneInfo

from PIL import Image
import requests


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_v1'
API = 'https://api.openai.com/v1/chat/completions'
GENERATION = dict(model='gpt-4o-2024-08-06', temperature=0, top_p=1, max_tokens=256, seed=0)
STAGES = ('pilot', '4', '8', 'bev')
CONDITIONS = dict(pilot=('M_N_4', 'U_N_4', 'M_N_8', 'U_N_8'),
                  **{'4': ('M_N_4', 'U_N_4'), '8': ('M_N_8', 'U_N_8'), 'bev': ('M_B_4',)})
WORKERS = 4
MAX_ATTEMPTS = 7
INPUT_USD_PER_MILLION = 2.50
OUTPUT_USD_PER_MILLION = 10.00
NANOS = 1_000_000_000
CAP = 12 * NANOS
PILOT_CAP = 11
OPTIONAL_CAP = 10
TERMINAL = {'ok', 'transport_failure'}


def now():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat(timespec='milliseconds')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value, *, replace=False):
    """Publish durable JSON or Markdown, never replacing an immutable record."""
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError('Runner may write only to the new experiment directory')
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                temporary.replace(path)
            else:
                os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def runner_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / '.runner.lock').open('a+') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another GPT-4o runner already holds the experiment lock') from None
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def require_preregistration():
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)

    prefix = git('rev-parse', '--show-prefix').decode().strip()
    if git('branch', '--show-current').strip() != b'main':
        raise RuntimeError('Run requires main')
    for name in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256'):
        path = OUT / name
        path_in_repo = prefix + path.relative_to(ROOT).as_posix()
        local = path.read_bytes()
        if any(local != git('show', f'{ref}:{path_in_repo}') for ref in ('HEAD', 'origin/main')):
            raise RuntimeError(f'{name} differs from the committed and pushed version')
    digest = hashlib.sha256((OUT / 'PREREGISTRATION.md').read_bytes()).hexdigest()
    if (OUT / 'PREREGISTRATION.sha256').read_text().split()[0] != digest:
        raise RuntimeError('Preregistration SHA256 does not match')


def api_key():
    """Read OPENAI_API_KEY from .env without sourcing shell or logging values."""
    for line in reversed((ROOT / '.env').read_text(encoding='utf-8').splitlines()):
        name, sep, value = line.strip().removeprefix('export ').partition('=')
        if sep and name.strip() == 'OPENAI_API_KEY':
            value = value.strip()
            if value and value[0] in ('"', "'") and value[-1] == value[0]:
                value = value[1:-1]
            if re.fullmatch(r'sk-[A-Za-z0-9_-]+', value):
                return value
            break
    raise RuntimeError('OPENAI_API_KEY is missing or invalid in .env')


def cost_nanos(usage):
    if not isinstance(usage, dict):
        return None
    tokens = (usage.get('prompt_tokens'), usage.get('completion_tokens'))
    if any(type(n) is not int or n < 0 for n in tokens):
        return None
    return tokens[0] * int(INPUT_USD_PER_MILLION * 1000) + tokens[1] * int(OUTPUT_USD_PER_MILLION * 1000)


@lru_cache(maxsize=4096)
def image_upper(path, digest):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Frozen image changed: {Path(path).name}')
    with Image.open(BytesIO(data)) as im:
        width, height = im.size
    scale = min(1, 2048 / max(width, height))
    width, height = width * scale, height * scale
    scale = max(1, 768 / min(width, height))
    # Allow the more expensive tiling if the provider scales up a small image.
    return 85 + 170 * math.ceil(width * scale / 512) * math.ceil(height * scale / 512)


def reserve(cell):
    image_tokens = sum(image_upper(path, digest) for path, digest in zip(cell['images'], cell['image_sha256'], strict=True))
    return cost_nanos(dict(prompt_tokens=image_tokens + len(cell['prompt'].encode('utf-8')) + 512,
                          completion_tokens=GENERATION['max_tokens']))


def request_body(cell):
    if cell['generation'] != GENERATION:
        raise ValueError('Unexpected frozen generation parameters')
    content = []
    for path, digest in zip(cell['images'], cell['image_sha256'], strict=True):
        data = Path(path).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'Frozen image changed: {Path(path).name}')
        with Image.open(BytesIO(data)) as im:
            mime = Image.MIME.get(im.format)
        if mime not in {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}:
            raise ValueError('Unsupported image format')
        encoded = base64.b64encode(data).decode('ascii')
        content.append({'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{encoded}', 'detail': 'high'}})
    content.append({'type': 'text', 'text': cell['prompt']})
    return dict(GENERATION, messages=[{'role': 'user', 'content': content}])


def attempt_name(cell, number):
    return f"{cell['cell_id']}_{number:02d}.json"


def response_path(cell):
    return OUT / 'responses' / f"{cell['cell_id']}.json"


class Ledger:
    """Account for usage and persist the full bound for requests of unknown cost."""

    def __init__(self):
        self.condition = threading.Condition()
        self.starts = {p.name: read(p) for p in (OUT / 'attempt_starts').glob('*.json')}
        self.attempts = {p.name: read(p) for p in (OUT / 'attempts').glob('*.json')}
        if not self.attempts.keys() <= self.starts.keys():
            raise RuntimeError('Attempt results have no matching dispatch records')
        self.orphans = self.starts.keys() - self.attempts.keys()
        self.spent = sum(cost_nanos(r['usage']) or 0 for r in self.attempts.values())
        self.uncertain = sum(self.starts[name]['reserved_nanodollars'] for name in self.starts
                             if name in self.orphans or cost_nanos(self.attempts[name]['usage']) is None)
        self.held = {}
        self.inflight = {}
        self.reason = 'unresolved_dispatch' if self.orphans else None

    @property
    def exposure(self):
        return self.spent + self.uncertain + sum(self.held.values()) + sum(self.inflight.values())

    def snapshot(self):
        return dict(updated_at=now(), input_usd_per_million=INPUT_USD_PER_MILLION,
                    output_usd_per_million=OUTPUT_USD_PER_MILLION, budget_usd=CAP / NANOS,
                    spent_usd=self.spent / NANOS, uncertain_reserve_usd=self.uncertain / NANOS,
                    inflight_reserve_usd=sum(self.inflight.values()) / NANOS,
                    queued_reserve_usd=sum(self.held.values()) / NANOS, exposure_usd=self.exposure / NANOS,
                    attempts_started=len(self.starts), attempts_settled=len(self.attempts),
                    unresolved_attempts=len(self.orphans), stop_reason=self.reason)

    def save(self):
        write(OUT / 'budget_ledger.json', self.snapshot(), replace=True)

    def halt(self, reason):
        with self.condition:
            self.reason = self.reason or reason
            self.condition.notify_all()

    def hold_wave(self, jobs):
        with self.condition:
            if self.reason:
                return False
            if self.spent >= CAP or self.exposure + sum(amount for _, _, amount in jobs) > CAP:
                self.reason = 'budget_stop'
                self.save()
                return False
            self.held.update((attempt_name(cell, number), amount) for cell, number, amount in jobs)
            return True

    def admit(self, cell, number, amount, digest, *, first_in_wave):
        name = attempt_name(cell, number)
        with self.condition:
            if not first_in_wave:
                self.condition.wait_for(lambda: self.reason or self.exposure + amount <= CAP
                                       or not (self.held or self.inflight))
                if not self.reason and self.exposure + amount > CAP:
                    self.reason = 'budget_stop'
            if self.reason or self.spent >= CAP:
                self.reason = self.reason or 'budget_stop'
                self.held.pop(name, None)
                self.condition.notify_all()
                self.save()
                return None
            if first_in_wave:
                assert self.held.pop(name) == amount
            start = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'], stage=cell['stage'],
                         config=cell['config'], scene_id=cell['scene_id'], qid=cell['qid'], attempt=number,
                         started_at=now(), reserved_nanodollars=amount, reserved_cost_usd=amount / NANOS,
                         request_body_sha256=digest, content_order='images then text')
            write(OUT / 'attempt_starts' / name, start)
            self.starts[name] = start
            self.inflight[name] = amount
            self.save()
            return start

    def settle(self, cell, number, record):
        name = attempt_name(cell, number)
        with self.condition:
            write(OUT / 'attempts' / name, record)
            self.attempts[name] = record
            reserved = self.inflight.pop(name)
            actual = cost_nanos(record['usage'])
            if actual is None:
                self.uncertain += reserved
            else:
                self.spent += actual
            if self.spent >= CAP or self.exposure > CAP:
                self.reason = self.reason or 'budget_stop'
            self.save()
            self.condition.notify_all()


_KEY_LIKE = re.compile(r'sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}')


def request(secret, body):
    began = time.monotonic()
    fields = dict(status='transport_failure', model=None, system_fingerprint=None,
                  usage=None, answer=None, raw_response=None, response_json=None,
                  http_status=None, retry_allowed=False)
    try:
        response = requests.post(API, headers={'Authorization': 'Bearer ' + secret, 'Content-Type': 'application/json'},
                                 data=body, timeout=(20, 180), allow_redirects=False)
    except requests.RequestException as exc:
        fields.update(error_type=type(exc).__name__, retry_allowed=True,
                      latency_seconds=time.monotonic() - began)
        return fields

    safe = _KEY_LIKE.sub('[REDACTED]', response.text.replace(secret, '[REDACTED]'))
    try:
        parsed = json.loads(safe)
    except ValueError:
        parsed = None
    obj = parsed if isinstance(parsed, dict) else {}
    status = response.status_code
    error = obj.get('error')
    code = error.get('code') if isinstance(error, dict) else None
    fields.update(http_status=status, raw_response=safe, response_json=parsed, model=obj.get('model'),
                  system_fingerprint=obj.get('system_fingerprint'), usage=obj.get('usage'),
                  retry_allowed=(status == 429 or 500 <= status < 600) and code != 'insufficient_quota',
                  latency_seconds=time.monotonic() - began)
    if status in {401, 403, 404} or code == 'insufficient_quota':
        fields['stop_reason'] = 'api_access_or_quota_error'
    if status == 200:
        if fields['model'] != GENERATION['model']:
            fields['stop_reason'] = 'model_snapshot_mismatch'
        elif cost_nanos(fields['usage']) is None:
            fields['stop_reason'] = 'missing_usage_for_successful_request'
        else:
            try:
                answer = obj['choices'][0]['message']['content']
            except (KeyError, TypeError, IndexError):
                answer = None
            if isinstance(answer, str) and answer.strip():
                fields.update(status='ok', answer=answer)
            else:
                fields['error_type'] = 'UnparseableFinalAnswer'
    return fields


def finish(cell, attempt):
    record = dict(cell)
    record.update({k: attempt[k] for k in ('status', 'answer', 'model', 'system_fingerprint', 'usage',
                  'raw_response', 'response_json', 'http_status', 'latency_seconds', 'completed_at')})
    record['attempts'] = attempt['attempt']
    record['raw_response_file'] = 'attempts/' + attempt_name(cell, attempt['attempt'])
    write(response_path(cell), record)


def next_attempt(cell, ledger):
    path = response_path(cell)
    if path.is_file():
        response = read(path)
        if response.get('status') not in TERMINAL or response.get('cell_sha256') != cell['cell_sha256']:
            raise RuntimeError(f'Unexpected saved response: {cell["cell_id"]}')
        return None
    for number in range(1, MAX_ATTEMPTS + 1):
        record = ledger.attempts.get(attempt_name(cell, number))
        if record is None:
            return number
        if record['cell_sha256'] != cell['cell_sha256']:
            raise RuntimeError('Attempt belongs to a different frozen cell')
        if record['status'] == 'ok' or not record['retry_allowed'] or number == MAX_ATTEMPTS:
            finish(cell, record)
            return None
    raise AssertionError('Retry state is inconsistent')


class Wave:
    def __init__(self, ledger, secret):
        self.ledger = ledger
        self.secret = secret
        self.order = threading.Condition()
        self.next = 0

    def work(self, index, cell, number, amount, body):
        ledger = self.ledger
        digest = hashlib.sha256(body).hexdigest()
        with self.order:
            self.order.wait_for(lambda: index == self.next)
            try:
                start = ledger.admit(cell, number, amount, digest, first_in_wave=True)
            finally:
                self.next += 1
                self.order.notify_all()
        while start is not None:
            record = dict(start, **request(self.secret, body), completed_at=now())
            if record.get('stop_reason'):
                ledger.halt(record['stop_reason'])
            ledger.settle(cell, number, record)
            if record['status'] == 'ok' or not record['retry_allowed'] or number == MAX_ATTEMPTS:
                finish(cell, record)
                return
            delay = 2 ** (number - 1)
            with ledger.condition:
                if ledger.condition.wait_for(lambda: ledger.reason, timeout=delay):
                    return
            number += 1
            start = ledger.admit(cell, number, amount, digest, first_in_wave=False)


def counts(cells):
    return Counter(read(response_path(cell))['status'] if response_path(cell).exists() else 'pending'
                   for cell in cells)


def checkpoint(stage, cells, ledger, *, skipped=False):
    tally = counts(cells)
    state = dict(stage=stage, updated_at=now(), planned=len(cells), counts=dict(tally), pending=tally['pending'],
                 complete=bool(cells) and not tally['pending'], skipped=skipped, stop_reason=ledger.reason,
                 budget=ledger.snapshot())
    write(OUT / f'checkpoint_{stage}.json', state, replace=True)
    return state


def pause_note(stage, cells, ledger):
    state = checkpoint(stage, cells, ledger)
    text = (f"\n## {now()}\n\n阶段 `{stage}` 因费用保护暂停。已终结 "
            f"{len(cells) - state['pending']}/{len(cells)} 格。"
            f"返回 usage 的累计花费为 ${ledger.spent / NANOS:.6f}，另保留未知费用 "
            f"${ledger.uncertain / NANOS:.6f}，预算上限 $12。\n")
    path = OUT / 'PAUSE_NOTE.md'
    earlier = path.read_text(encoding='utf-8') if path.exists() else '# GPT-4o 暂停记录\n'
    write(path, earlier + text, replace=True)


def record_interruptions(ledger):
    path = OUT / 'interrupted_cells.json'
    previous = read(path) if path.exists() else []
    recorded = {item['attempt_start_file'] for item in previous}
    additional = [dict(ledger.starts[name], attempt_start_file=f'attempt_starts/{name}',
                       status='unknown_completion') for name in sorted(ledger.orphans)
                  if f'attempt_starts/{name}' not in recorded]
    if additional:
        write(path, previous + additional, replace=True)


def pilot_report(cells, ledger):
    condition_stats = {}
    for condition in CONDITIONS['pilot']:
        successes = [read(response_path(c)) for c in cells if c['config'] == condition and response_path(c).exists()]
        successes = [r for r in successes if r['status'] == 'ok']
        count = len(successes)
        condition_stats[condition] = dict(ok=count, mean_prompt_tokens=mean(r['usage']['prompt_tokens'] for r in successes) if count else None,
            mean_completion_tokens=mean(r['usage']['completion_tokens'] for r in successes) if count else None,
            estimated_500_cost_usd=500 * mean(cost_nanos(r['usage']) for r in successes) / NANOS if count else None,
            response_models=sorted({r['model'] for r in successes}),
            system_fingerprints=sorted({r['system_fingerprint'] for r in successes}, key=str))
    succeeded = sum(c['ok'] for c in condition_stats.values())
    estimate = sum(c['estimated_500_cost_usd'] for c in condition_stats.values()) if succeeded == 20 else None
    allowed = estimate is not None and estimate <= PILOT_CAP and ledger.reason is None
    stats = dict(successful=succeeded, eligible_for_test=allowed, estimated_test_usd=estimate,
                 estimated_stage_4_usd=sum(condition_stats[c]['estimated_500_cost_usd'] for c in CONDITIONS['4']) if estimate is not None else None,
                 estimated_stage_8_usd=sum(condition_stats[c]['estimated_500_cost_usd'] for c in CONDITIONS['8']) if estimate is not None else None,
                 pilot_spent_usd=ledger.spent / NANOS, conditions=condition_stats, stop_reason=ledger.reason)
    lines = ['# GPT-4o 开发集试跑', '', f'开发集 5 题，四个条件共 20 格，成功解析 {succeeded} 格。', '',
             '| 条件 | 成功 | 平均输入 token | 平均输出 token | 500 题费用预估 | model | system_fingerprint |',
             '|---|---:|---:|---:|---:|---|---|']
    for condition, row in condition_stats.items():
        prompt = f"{row['mean_prompt_tokens']:.1f}" if row['ok'] else '—'
        completion = f"{row['mean_completion_tokens']:.1f}" if row['ok'] else '—'
        cost = f"${row['estimated_500_cost_usd']:.4f}" if row['ok'] else '—'
        models = ', '.join(row['response_models']) or '—'
        fingerprints = ', '.join(str(s) if s is not None else 'null' for s in row['system_fingerprints']) or '—'
        lines.append(f"| {condition} | {row['ok']} | {prompt} | {completion} | {cost} | {models} | {fingerprints} |")
    lines += ['', f"试跑已知费用 ${stats['pilot_spent_usd']:.6f}。输入按每百万 token ${INPUT_USD_PER_MILLION:.2f}，"
                  f'输出按每百万 token ${OUTPUT_USD_PER_MILLION:.2f}。']
    if estimate is None:
        lines += ['试跑未全部成功，正式运行暂停。']
    else:
        lines += [f"4 帧阶段预计 ${stats['estimated_stage_4_usd']:.4f}，8 帧阶段预计 ${stats['estimated_stage_8_usd']:.4f}，合计 ${estimate:.4f}。",
                  '估算按每条件 500 题计算，未计入重试或可选 BEV 阶段。',
                  '费用门槛通过。' if allowed else '未通过试跑门槛，正式运行暂停。']
    write(OUT / 'pilot_metrics.json', stats)
    write(OUT / 'PILOT.md', '\n'.join(lines) + '\n')
    return allowed


def stage_gate(stage, ledger):
    if stage == 'pilot':
        return
    if not read(OUT / 'pilot_metrics.json')['eligible_for_test']:
        raise RuntimeError('Pilot gate did not authorize test calls')
    prior = {'4': ('pilot',), '8': ('pilot', '4'), 'bev': ('pilot', '4', '8')}[stage]
    for earlier in prior:
        if not read(OUT / f'checkpoint_{earlier}.json')['complete']:
            raise RuntimeError(f'Earlier stage {earlier} is incomplete')
    if stage == 'bev' and not (OUT / 'checkpoint_bev.json').exists() and ledger.spent > OPTIONAL_CAP * NANOS:
        ledger.reason = 'optional_threshold'


def question_groups(cells, stage):
    groups = []
    identities = set()
    for identity, subset in groupby(cells, key=lambda cell: (cell['scene_id'], str(cell['qid']))):
        group = list(subset)
        if (identity in identities or tuple(c['config'] for c in group) != CONDITIONS[stage]
                or any(c['stage'] != stage for c in group)):
            raise ValueError('Frozen plan must keep the registered conditions adjacent by question')
        identities.add(identity)
        groups.append(group)
    if len(identities) != (5 if stage == 'pilot' else 500):
        raise ValueError('Unexpected frozen question count')
    return groups


def run(stage):
    import gpt4o_v1_inputs as inputs

    with runner_lock():
        require_preregistration()
        ledger = Ledger()
        if ledger.orphans:
            record_interruptions(ledger)
            ledger.save()
            raise RuntimeError('Unresolved dispatch records retained in interrupted_cells.json')
        stage_gate(stage, ledger)
        if ledger.reason == 'optional_threshold':
            print(json.dumps(checkpoint(stage, [], ledger, skipped=True)), flush=True)
            return 0
        plan = inputs.prepare(stage)
        cells = plan['cells']
        groups = question_groups(cells, stage)
        if stage == 'pilot' and (OUT / 'pilot_metrics.json').exists():
            return 0 if read(OUT / 'pilot_metrics.json')['eligible_for_test'] else 3
        secret = api_key()
        initial = len(cells) - counts(cells)['pending']
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            groups_per_wave = WORKERS // len(CONDITIONS[stage])
            for offset in range(0, len(groups), groups_per_wave):
                if ledger.reason:
                    break
                jobs = []
                for group in groups[offset:offset + groups_per_wave]:
                    for cell in group:
                        number = next_attempt(cell, ledger)
                        if number is not None:
                            jobs.append((cell, number, reserve(cell)))
                if not jobs:
                    continue
                bodies = [json.dumps(request_body(cell), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                          for cell, _, _ in jobs]
                if not ledger.hold_wave(jobs):
                    break
                wave = Wave(ledger, secret)
                futures = [pool.submit(wave.work, i, *job, body) for i, (job, body) in enumerate(zip(jobs, bodies, strict=True))]
                for future in futures:
                    future.result()
                if offset % 10 == 0 or ledger.reason:
                    state = checkpoint(stage, cells, ledger)
                    print(json.dumps(state, ensure_ascii=False), flush=True)
        ledger.save()
        state = checkpoint(stage, cells, ledger)
        print(json.dumps(dict(resumed_from=initial, **state), ensure_ascii=False), flush=True)
        if ledger.reason == 'budget_stop':
            pause_note(stage, cells, ledger)
            return 4
        if stage == 'pilot':
            return 0 if pilot_report(cells, ledger) else 3
        if not state['complete'] or ledger.reason:
            raise RuntimeError('Stage stopped before all cells were settled')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=(*STAGES, 'status'))
    args = parser.parse_args()
    if args.stage == 'status':
        ledger = Ledger()
        print(json.dumps(ledger.snapshot(), ensure_ascii=False, indent=2))
        return 0
    return run(args.stage)


if __name__ == '__main__':
    raise SystemExit(main())
