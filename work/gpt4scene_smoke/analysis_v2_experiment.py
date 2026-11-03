#!/usr/bin/env python3
"""Frozen additional experiments; all writes are confined to results/analysis_v2.

No original annotation or credential file is read by freeze/validate/status/resource.
Only the explicit run command can dispatch requests. Thinking requires an explicit
approval flag when its immutable plan is frozen. Thinking adds only
enable_thinking=True; the provider's default reasoning limit is reserved for
budget protection, without sending an extra thinking_budget parameter.
"""
import argparse
import base64
import collections
import concurrent.futures
import contextlib
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import shutil
import threading
import time
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/analysis_v2'
BASE = ROOT / 'results/baseline_v1'
DEV = ROOT / 'results/improve_v1'
TEST_SHA256 = '879a7840c1745d61d9c32535aaa8d7cef1b8cf5ca79c68e05ef3b3d591973832'
DEV_SHA256 = 'a0f5a6b1359d22e4505579f1d0e7f2b8e15a5b56eb0e794bb74b87c245d73d1d'
GEN = dict(model='qwen3-vl-plus', temperature=0, top_p=1,
           enable_thinking=False, max_tokens=256)
PHASES = ('test', 'thinking')
INPUT_UPPER = 8000
DEFAULT_THINKING_UPPER = 81920
BUDGET_MICROCNY = 30_000_000
RETRY_HTTP = {403, 408, 409, 429, 500, 502, 503, 504}
ACCOUNT_CODES = {'Arrearage', 'AccessDenied.Unpurchased'}


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def redact_secret(value, secret):
    """Replace only the actual runtime key, retaining every other response field."""
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, '[REDACTED]')
    if isinstance(value, dict):
        return {redact_secret(k, secret): redact_secret(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_secret(v, secret) for v in value]
    return value


def verify_provenance(path, cache=None):
    """The root-prepared manifest freezes analysis code and prior result sources."""
    provenance = read(path)
    files = provenance.get('files')
    if not isinstance(files, dict) or not files:
        raise ValueError('Input provenance must contain a nonempty files hash dictionary')
    cache = {} if cache is None else cache
    for name, digest in files.items():
        source = Path(name)
        if not source.is_absolute():
            source = ROOT / source
        source = source.resolve()
        if source.name.startswith('.env') or source == (ROOT / 'data/annotation/scanqa_val.json').resolve():
            raise ValueError('Original annotation and credential files cannot be provenance inputs')
        if source == Path(path).resolve() or source.name in {'test_request_plan.json', 'thinking_request_plan.json'}:
            raise ValueError('Provenance must not contain itself or request plans')
        key = str(source)
        if key not in cache:
            cache[key] = sha(source)
        if cache[key] != digest:
            raise ValueError(f'Frozen provenance source mismatch: {name}')
    return len(files)


def write(path, value, replace=False):
    """Atomic immutable writes by default, never outside the new output tree."""
    path = Path(path)
    if not path.resolve().is_relative_to(OUT.resolve()):
        raise ValueError('Write outside analysis_v2 is forbidden')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f'.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def select_frames(paths, count):
    """Identical endpoint-inclusive uniform index semantics to run.select_frames."""
    if not 1 <= count <= len(paths):
        raise ValueError('Invalid frame count')
    indices = [0] if count == 1 else [round(i * (len(paths) - 1) / (count - 1))
                                    for i in range(count)]
    return [paths[i] for i in indices]


def phases(value):
    return PHASES if value == 'all' else (value,)


def plan_path(phase):
    return OUT / f'{phase}_request_plan.json'


def reserve_microcny(generation):
    output = generation['max_tokens']
    if generation.get('enable_thinking'):
        if generation.get('thinking_budget') is not None:
            raise ValueError('An extra thinking cap is not authorized')
        output += DEFAULT_THINKING_UPPER
    return INPUT_UPPER + 10 * output


def known_usage_microcny(usage):
    """Completion usage includes reasoning; never count reasoning details twice."""
    if not isinstance(usage, dict):
        return None
    tokens = [usage.get('prompt_tokens'), usage.get('completion_tokens')]
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in tokens):
        return None
    return tokens[0] + 10 * tokens[1]


def settlement(record, original_reserve):
    known = known_usage_microcny(record.get('usage'))
    if known is None:
        return 0, original_reserve
    if record.get('status') == 'ok':
        return known, 0
    # A failed response does not establish that all billable work was reported.
    # Keep its total exposure at least its original upper bound without counting
    # an already reported amount twice.
    return known, max(0, original_reserve - known)


def checked_source_images(images, source_root, frozen, cache):
    result = []
    for value in images:
        path = Path(value)
        relative = str(path.relative_to(source_root))
        if relative not in frozen:
            raise ValueError(f'Image absent from old frozen manifest: {relative}')
        if value not in cache:
            cache[value] = sha(path)
        if cache[value] != frozen[relative]:
            raise ValueError(f'Old image hash mismatch: {relative}')
        result.append(cache[value])
    return result


def freeze_phase(phase, prereg, thinking_approved=False):
    if phase not in PHASES:
        raise ValueError('Unknown experiment phase')
    destination = plan_path(phase)
    if destination.exists():
        raise RuntimeError(f'Plan already frozen: {destination.name}')
    if phase == 'thinking' and not thinking_approved:
        raise RuntimeError('Thinking plan needs explicit --thinking-approved')
    prereg = Path(prereg).resolve()
    if not prereg.is_file():
        raise ValueError('Pre-registration file must exist before freezing')
    provenance_file = OUT / 'input_provenance.json'
    if not provenance_file.is_file():
        raise ValueError('input_provenance.json must exist before freezing')
    verify_provenance(provenance_file)
    source_root = BASE if phase == 'test' else DEV
    split = source_root / ('eval_set.json' if phase == 'test' else 'dev_set.json')
    expected = TEST_SHA256 if phase == 'test' else DEV_SHA256
    if sha(split) != expected:
        raise ValueError('Frozen split does not match the pre-existing exact IDs')
    source_plan = source_root / ('request_plan.json' if phase == 'test'
                                 else 'dev_request_plan.json')
    source_paths = [split, source_plan, source_root / 'input_manifest.json',
                    source_root / 'frozen_hashes.json', source_root / 'config_P.json',
                    BASE / 'request_plan.json', provenance_file]
    rows = read(split)
    old_plan = read(source_plan)
    source_name = 'P' if phase == 'test' else 'P0'
    original = [x for x in old_plan['cells'] if x['config'] == source_name]
    lookup = {(x['scene_id'], str(x['qid'])): x for x in original}
    expected_n = 500 if phase == 'test' else 200
    if len(rows) != expected_n or len(lookup) != expected_n:
        raise ValueError('Unexpected frozen split or source-plan size')
    manifest = read(source_root / 'input_manifest.json')
    frozen = read(source_root / 'frozen_hashes.json')
    endpoint = read(BASE / 'request_plan.json')['endpoint']
    parsed = urlsplit(endpoint)
    if (parsed.scheme != 'https' or parsed.query or parsed.username or not parsed.hostname or
            not (parsed.hostname == 'dashscope.aliyuncs.com' or
                 parsed.hostname.endswith('.cn-beijing.maas.aliyuncs.com'))):
        raise ValueError('Unexpected frozen baseline endpoint')
    config = read(source_root / 'config_P.json')
    if any(config.get(k) != v for k, v in GEN.items()):
        raise ValueError('Baseline P generation parameters have changed')
    cache = {}
    jobs = []
    for condition in (('no_bev', 'frames16') if phase == 'test' else ('thinking',)):
        for row in rows:
            old = lookup[(row['scene_id'], str(row['qid']))]
            entry = manifest[row['scene_id']]
            p_images = entry['P']
            if len(p_images) != 33 or old['images'] != p_images or old['generation'] != GEN:
                raise ValueError('Source request no longer matches exact P inputs/generation')
            expected_prompt = row['prompt'] + ' Answer in a short English word or phrase. Do not answer using an object ID.'
            if old['prompt'] != expected_prompt:
                raise ValueError('Source P prompt mismatch')
            selected = (p_images[1:] if condition == 'no_bev' else
                        [p_images[0], *select_frames(p_images[1:], 16)] if condition == 'frames16'
                        else p_images)
            generation = dict(GEN)
            if condition == 'thinking':
                generation.update(enable_thinking=True)
            stage = 'test' if phase == 'test' else 'dev'
            cell = dict(cell_id=f"{stage}_{condition}_{row['scene_id']}_{row['qid']}",
                        phase=phase, stage=stage, config=condition,
                        scene_id=row['scene_id'], qid=row['qid'],
                        question_type=old['question_type'], prompt=old['prompt'],
                        prompt_sha256=hashlib.sha256(old['prompt'].encode()).hexdigest(),
                        images=list(selected),
                        image_sha256=checked_source_images(selected, source_root, frozen, cache),
                        generation=generation, source_cell_id=old['cell_id'])
            cell['reserved_cost_microcny'] = reserve_microcny(generation)
            cell['cell_sha256'] = canonical_sha(cell)
            jobs.append(cell)
    random.Random(0).shuffle(jobs)
    payload = dict(schema_version=2, created_at=now(), phase=phase, seed=0,
                   endpoint=endpoint, model=GEN['model'], split_file=str(split),
                   split_sha256=expected, prereg_file=str(prereg), prereg_sha256=sha(prereg),
                   input_provenance_file=str(provenance_file), input_provenance_sha256=sha(provenance_file),
                   runner_file=str(Path(__file__).resolve()), runner_sha256=sha(__file__),
                   concurrency=dict(default_workers=12, maximum_workers=12,
                                    basis='same ceiling as existing improve_v1 execute(workers=12)'),
                   thinking_approved=bool(thinking_approved and phase == 'thinking'),
                   source_sha256={str(p): sha(p) for p in source_paths},
                   accounting=dict(budget_cny=30, input_tokens_upper=INPUT_UPPER,
                                   price_input_cny_per_million=1,
                                   price_output_cny_per_million=10,
                                   default_thinking_tokens_upper=DEFAULT_THINKING_UPPER,
                                   thinking_budget_parameter_sent=False,
                                   budget_guard='settled known usage + uncertain failed/unknown reserves + in-flight worst-case reserves <=30CNY; successful complete usage releases unused reserve',
                                   scope='new analysis_v2 attempts only; prior costs separate'),
                   retry=dict(max_attempts=4, backoff_seconds=[1, 2, 4],
                              timeout_connect_seconds=20, timeout_read_seconds=180,
                              retry_http=sorted(RETRY_HTTP), account_circuit_breaker=sorted(ACCOUNT_CODES)),
                   cells=jobs)
    write(destination, payload)
    write(destination.with_suffix('.sha256.json'), dict(file=destination.name, sha256=sha(destination)))
    return dict(phase=phase, planned=len(jobs), plan_sha256=sha(destination),
                first_attempt_reservation_cny=sum(c['reserved_cost_microcny'] for c in jobs) / 1e6)


def load_plans(phase='all', allow_missing=False):
    found = []
    for name in phases(phase):
        path = plan_path(name)
        if not path.exists():
            if allow_missing:
                continue
            raise ValueError(f'Phase is not frozen: {name}')
        checksum = path.with_suffix('.sha256.json')
        if not checksum.exists() or sha(path) != read(checksum)['sha256']:
            raise ValueError(f'Frozen request plan checksum mismatch: {name}')
        plan = read(path)
        if plan.get('phase') != name or plan.get('seed') != 0:
            raise ValueError('Frozen phase or seed mismatch')
        found.append(plan)
    return found


def validate(phase='all'):
    plans = load_plans(phase)
    checked = {}
    ids = set()
    for plan in plans:
        for path, digest in {**plan['source_sha256'], plan['prereg_file']: plan['prereg_sha256'],
                             plan['runner_file']: plan['runner_sha256']}.items():
            if path not in checked:
                checked[path] = sha(path)
            if checked[path] != digest:
                raise ValueError(f'Frozen source/pre-registration/code mismatch: {path}')
        if sha(plan['input_provenance_file']) != plan['input_provenance_sha256']:
            raise ValueError('Frozen provenance manifest checksum mismatch')
        verify_provenance(plan['input_provenance_file'], checked)
        if plan['phase'] == 'thinking' and not plan['thinking_approved']:
            raise ValueError('Thinking authorization flag was not frozen')
        for cell in plan['cells']:
            valid_configs = {'no_bev', 'frames16'} if plan['phase'] == 'test' else {'thinking'}
            expected_stage = 'test' if plan['phase'] == 'test' else 'dev'
            if (cell['phase'] != plan['phase'] or cell['stage'] != expected_stage or
                    cell['config'] not in valid_configs):
                raise ValueError('Cell phase/config/stage mismatch')
            expected_generation = dict(GEN)
            if cell['config'] == 'thinking':
                expected_generation['enable_thinking'] = True
            if cell['generation'] != expected_generation:
                raise ValueError('Generation differs from P0 beyond the registered thinking switch')
            unsigned = {k: v for k, v in cell.items() if k != 'cell_sha256'}
            if cell['cell_sha256'] != canonical_sha(unsigned) or cell['cell_id'] in ids:
                raise ValueError('Cell checksum mismatch or duplicate ID')
            ids.add(cell['cell_id'])
            if reserve_microcny(cell['generation']) != cell['reserved_cost_microcny']:
                raise ValueError('Cell reservation mismatch')
            if len(cell['images']) != len(cell['image_sha256']):
                raise ValueError('Image/hash list length mismatch')
            for path, digest in zip(cell['images'], cell['image_sha256']):
                if path not in checked:
                    checked[path] = sha(path)
                if checked[path] != digest:
                    raise ValueError(f'Frozen input image mismatch: {path}')
    return dict(valid=True, phases=[p['phase'] for p in plans], cells=len(ids),
                unique_files_checked=len(checked), api_called=False)


def attempt_paths(cell_id, number):
    name = f'{cell_id}_{number}.json'
    return OUT / 'attempt_starts' / name, OUT / 'attempts' / name


def state(cell):
    destination = OUT / 'responses' / f"{cell['cell_id']}.json"
    for number in range(1, 5):
        started, completed = attempt_paths(cell['cell_id'], number)
        if started.exists() and not completed.exists():
            return 'unknown_dispatch'
        if completed.exists() and not started.exists():
            return 'invalid_attempt_log'
        if started.exists():
            if read(started).get('cell_sha256') != cell['cell_sha256']:
                return 'invalid_attempt_log'
    if destination.exists():
        saved = read(destination)
        if saved.get('cell_sha256') != cell['cell_sha256']:
            return 'invalid_response_log'
        return saved['status']
    for number in range(1, 5):
        _, completed = attempt_paths(cell['cell_id'], number)
        if completed.exists() and read(completed).get('status') == 'ok':
            return 'completed_unassembled'
    return 'pending'


def status(phase='all'):
    plans = load_plans(phase, allow_missing=True)
    by = {}
    for plan in plans:
        for config in sorted({c['config'] for c in plan['cells']}):
            cells = [c for c in plan['cells'] if c['config'] == config]
            by[config] = dict(planned=len(cells), counts=dict(collections.Counter(state(c) for c in cells)))
    starts = [read(p) for p in sorted((OUT / 'attempt_starts').glob('*.json'))]
    attempts = [read(p) for p in sorted((OUT / 'attempts').glob('*.json'))]
    completed_by_name = {p.name: read(p) for p in sorted((OUT / 'attempts').glob('*.json'))}
    original = known = uncertain = inflight = 0
    for path in sorted((OUT / 'attempt_starts').glob('*.json')):
        started = read(path)
        reserve = started.get('original_reserve_microcny', started['reserved_cost_microcny'])
        original += reserve
        if path.name in completed_by_name:
            settled, retained = settlement(completed_by_name[path.name], reserve)
            known += settled
            uncertain += retained
        else:
            uncertain += reserve
            inflight += reserve
    return dict(by_configuration=by, attempts_started=len(starts), attempts_completed=len(attempts),
                reserved_cny=(known + uncertain) / 1e6, budget_exposure_cny=(known + uncertain) / 1e6,
                original_cumulative_reservation_cny=original / 1e6,
                known_settled_cny=known / 1e6, uncertain_reserve_cny=uncertain / 1e6,
                uncertain_includes_inflight=True,
                completed_uncertain_reserve_cny=(uncertain - inflight) / 1e6,
                inflight_worst_case_cny=inflight / 1e6,
                nominal_known_usage_cny=known / 1e6,
                usage_missing=sum(known_usage_microcny(a.get('usage')) is None for a in attempts),
                budget_cny=30, actual_bill='unknown', prior_costs='separate; not charged to this new reservation ledger')


def read_runtime_config(env_file):
    """Literal configuration only, called exclusively by run; never returned/logged."""
    accepted = {'VLM_API_KEY', 'DASHSCOPE_API_KEY', 'VLM_API_URL', 'VLM_MODEL',
                'OPENAI_API_KEY', 'GEMINI_API_KEY'}
    values = {}
    path = Path(env_file)
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('export '):
                line = line[7:].strip()
            name, separator, value = line.partition('=')
            name, value = name.strip(), value.strip()
            if not separator or name not in accepted:
                raise ValueError(f'Unsupported runtime configuration entry at line {number}')
            if value[:1] in {"'", '"'}:
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError('Malformed runtime configuration quote')
                value = value[1:-1]
            values[name] = value
    for name in accepted:
        if os.environ.get(name):
            values[name] = os.environ[name]
    return values


def parse_answer(body):
    choice = body['choices'][0]
    message = choice.get('message') or {}
    answer = message.get('content')
    if isinstance(answer, list):
        answer = ''.join(p.get('text', '') for p in answer if isinstance(p, dict))
    return answer if isinstance(answer, str) else '', message.get('reasoning_content'), choice.get('finish_reason')


class Client:
    def __init__(self, endpoint, key):
        self.endpoint, self.key = endpoint, key
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.condition = threading.Condition(self.lock)
        self.reason = None
        self.accounting = {}
        for path in sorted((OUT / 'attempt_starts').glob('*.json')):
            started = read(path)
            original = started.get('original_reserve_microcny', started['reserved_cost_microcny'])
            completed_path = OUT / 'attempts' / path.name
            if completed_path.exists():
                completed = read(completed_path)
                known, uncertain = settlement(completed, original)
                for key_name, expected in [('original_reserve_microcny', original),
                                           ('settled_known_microcny', known),
                                           ('uncertain_reserve_microcny', uncertain)]:
                    if key_name in completed and completed[key_name] != expected:
                        raise RuntimeError('Saved attempt budget settlement is inconsistent')
                active = False
            else:
                known, uncertain, active = 0, original, True
            self.accounting[path.name] = dict(original_reserve_microcny=original,
                    settled_known_microcny=known, uncertain_reserve_microcny=uncertain, inflight=active)
        self.reserved = sum(x['settled_known_microcny'] + x['uncertain_reserve_microcny']
                            for x in self.accounting.values())
        if self.reserved > BUDGET_MICROCNY:
            raise RuntimeError('Existing known cost plus uncertain exposure exceeds the new-analysis budget')

    def budget_snapshot(self):
        """Caller holds the accounting lock whenever a runner can be active."""
        known = sum(x['settled_known_microcny'] for x in self.accounting.values())
        uncertain = sum(x['uncertain_reserve_microcny'] for x in self.accounting.values())
        inflight = sum(x['uncertain_reserve_microcny'] for x in self.accounting.values() if x['inflight'])
        if self.reserved != known + uncertain:
            raise RuntimeError('Budget accounting invariant failed')
        return dict(updated_at=now(), budget_cny=30, reserved_cny=self.reserved / 1e6,
                    budget_exposure_cny=(known + uncertain) / 1e6,
                    original_cumulative_reservation_cny=sum(x['original_reserve_microcny']
                                                          for x in self.accounting.values()) / 1e6,
                    known_settled_cny=known / 1e6, uncertain_reserve_cny=uncertain / 1e6,
                    uncertain_includes_inflight=True,
                    completed_uncertain_reserve_cny=(uncertain - inflight) / 1e6,
                    inflight_worst_case_cny=inflight / 1e6,
                    inflight_attempts=sum(x['inflight'] for x in self.accounting.values()),
                    attempts_started=len(self.accounting), stop_reason=self.reason)

    def save_budget(self):
        write(OUT / 'budget_ledger.json', self.budget_snapshot(), replace=True)

    def halt(self, reason):
        with self.condition:
            self.reason = self.reason or reason
            self.stop.set()
            self.condition.notify_all()

    def admit(self, cell, number, request_file):
        """Reserve before dispatch; wait for active calls to settle when needed."""
        started, _ = attempt_paths(cell['cell_id'], number)
        reserve = cell['reserved_cost_microcny']
        with self.condition:
            while True:
                if self.stop.is_set():
                    return None
                if self.reserved + reserve <= BUDGET_MICROCNY:
                    break
                if any(x['inflight'] for x in self.accounting.values()):
                    self.condition.wait(timeout=1)
                    continue
                self.reason = self.reason or 'budget_stopped'
                self.stop.set()
                write(OUT / 'budget_stop.json', dict(stopped_at=now(), cell_id=cell['cell_id'],
                      budget_exposure_cny=self.reserved / 1e6, next_reservation_cny=reserve / 1e6,
                      budget_cny=30, dispatched=False), replace=True)
                self.save_budget()
                self.condition.notify_all()
                return None
            record = dict(cell_id=cell['cell_id'], cell_sha256=cell['cell_sha256'],
                          config=cell['config'], stage=cell['stage'], phase=cell['phase'],
                          scene_id=cell['scene_id'], qid=cell['qid'], attempt=number,
                          started_at=now(), request_file=str(request_file),
                          reserved_cost_microcny=reserve, reserved_cost_cny=reserve / 1e6,
                          original_reserve_microcny=reserve, settled_known_microcny=0,
                          uncertain_reserve_microcny=reserve)
            write(started, dict(record, status='started', usage=None, raw_response=None))
            self.accounting[started.name] = dict(original_reserve_microcny=reserve,
                    settled_known_microcny=0, uncertain_reserve_microcny=reserve, inflight=True)
            self.reserved += reserve
            self.save_budget()
            return record

    def settle(self, cell, number, record):
        """Publish complete response and its cost settlement atomically under lock."""
        started, completed = attempt_paths(cell['cell_id'], number)
        with self.condition:
            previous = self.accounting[started.name]
            original = previous['original_reserve_microcny']
            known, uncertain = settlement(record, original)
            record.update(original_reserve_microcny=original, settled_known_microcny=known,
                          uncertain_reserve_microcny=uncertain)
            write(completed, record)
            self.reserved += known + uncertain - previous['settled_known_microcny'] - previous['uncertain_reserve_microcny']
            self.accounting[started.name] = dict(original_reserve_microcny=original,
                    settled_known_microcny=known, uncertain_reserve_microcny=uncertain, inflight=False)
            if self.reserved > BUDGET_MICROCNY:
                self.reason = self.reason or 'observed_usage_exceeds_reserved_upper_bound'
                self.stop.set()
            self.save_budget()
            self.condition.notify_all()

    def finish(self, cell, attempt, number):
        destination = OUT / 'responses' / f"{cell['cell_id']}.json"
        result = dict(cell, status=attempt['status'], answer=attempt.get('answer'),
                      reasoning_content=attempt.get('reasoning_content'), usage=attempt.get('usage'),
                      response_id=attempt.get('response_id'), finish_reason=attempt.get('finish_reason'),
                      http_status=attempt.get('http_status'), latency_seconds=attempt.get('latency_seconds'),
                      original_reserve_microcny=attempt.get('original_reserve_microcny'),
                      settled_known_microcny=attempt.get('settled_known_microcny'),
                      uncertain_reserve_microcny=attempt.get('uncertain_reserve_microcny'),
                      attempts=number, raw_response_file=str(attempt_paths(cell['cell_id'], number)[1]),
                      completed_at=now())
        if destination.exists():
            if read(destination)['cell_sha256'] != cell['cell_sha256']:
                raise RuntimeError('Existing response belongs to a different frozen cell')
        else:
            write(destination, result)
        return result['status']

    def request(self, cell):
        current = state(cell)
        if current in {'unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'}:
            self.halt(current)
            return current
        if current in {'ok', 'transport_failure'}:
            return current
        for number in range(1, 5):
            _, ap = attempt_paths(cell['cell_id'], number)
            if ap.exists():
                completed = read(ap)
                if completed['status'] == 'ok' or not completed.get('retry_allowed') or number == 4:
                    return self.finish(cell, completed, number)
        if self.stop.is_set():
            return 'not_started'
        content = [{'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' +
                    base64.b64encode(Path(p).read_bytes()).decode('ascii')}} for p in cell['images']]
        content.append({'type': 'text', 'text': cell['prompt']})
        payload = dict(cell['generation'], messages=[dict(role='user', content=content)])
        raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        if len(raw) >= 16 * 1024 * 1024:
            raise ValueError('Serialized request exceeds the fixed16MiB request limit')
        request = dict(cell, endpoint=self.endpoint, request_body_sha256=hashlib.sha256(raw).hexdigest(),
                       request_bytes=len(raw), content_order='images then text')
        qp = OUT / 'requests' / f"{cell['cell_id']}.json"
        if qp.exists():
            if read(qp) != request:
                raise RuntimeError('Existing request differs from the frozen payload')
        else:
            write(qp, request)
        session = requests.Session()
        session.trust_env = False
        try:
            for number in range(1, 5):
                started, completed = attempt_paths(cell['cell_id'], number)
                if completed.exists():
                    continue
                if started.exists():
                    self.halt('unknown_dispatch')
                    return 'unknown_dispatch'
                if self.stop.is_set():
                    return 'not_started'
                record = self.admit(cell, number, qp)
                if record is None:
                    return 'budget_stopped' if self.reason == 'budget_stopped' else 'not_started'
                began = time.perf_counter()
                retry = False
                try:
                    response = session.post(self.endpoint,
                              headers={'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'},
                              data=raw, timeout=(20, 180))
                    try:
                        body = response.json()
                    except ValueError:
                        body = {}
                    safe_body = redact_secret(body, self.key)
                    safe_text = redact_secret(response.text, self.key)
                    fields = safe_body if isinstance(safe_body, dict) else {}
                    record.update(http_status=response.status_code, raw_response=safe_text,
                                  exact_api_key_redacted=(safe_body != body or safe_text != response.text),
                                  raw_response_redaction='exact runtime API key only; all other fields retained',
                                  response_json=safe_body, usage=fields.get('usage'),
                                  latency_seconds=time.perf_counter() - began)
                    if response.status_code == 200 and fields.get('choices'):
                        answer, reasoning, finish = parse_answer(fields)
                        record.update(status='ok', answer=answer, reasoning_content=reasoning,
                                      response_id=fields.get('id'), finish_reason=finish, retry_allowed=False)
                    else:
                        record['status'] = 'transport_failure'
                        error = fields.get('error') or {}
                        code = error.get('code') if isinstance(error, dict) else None
                        record['error_code'] = code
                        if code in ACCOUNT_CODES:
                            self.halt('account_blocked')
                        else:
                            retry = response.status_code in RETRY_HTTP
                        record['retry_allowed'] = retry
                except requests.RequestException as exc:
                    retry = True
                    record.update(status='transport_failure', http_status=None, raw_response=None,
                                  response_json=None, usage=None, error_type=type(exc).__name__,
                                  error_message=redact_secret(str(exc), self.key),
                                  latency_seconds=time.perf_counter() - began, retry_allowed=True)
                self.settle(cell, number, record)
                if record['status'] == 'ok':
                    if (record.get('usage') or {}).get('prompt_tokens', 0) > INPUT_UPPER:
                        self.halt('observed_input_exceeds_reserved_upper_bound')
                    return self.finish(cell, record, number)
                if not retry or number == 4:
                    return self.finish(cell, record, number)
                if self.stop.wait(2 ** (number - 1)):
                    return 'not_started'
        finally:
            session.close()
        return 'attempts_exhausted'


@contextlib.contextmanager
def runner_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / '.runner.lock').open('a+') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another analysis_v2 runner is active') from None
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def run(phase, max_jobs, workers, env_file, conditions=None):
    if not 1 <= workers <= 12 or max_jobs < 1:
        raise ValueError('Use workers1..12 and a positive explicit max-jobs bound')
    with runner_lock():
        validate(phase)
        plans = load_plans(phase)
        endpoints = {p['endpoint'] for p in plans}
        if len(endpoints) != 1:
            raise ValueError('All phases must use the same frozen endpoint')
        cells = [c for p in plans for c in p['cells']]
        if conditions:
            unknown = set(conditions) - {c['config'] for c in cells}
            if unknown:
                raise ValueError('Requested condition is not present in the selected frozen phases')
            cells = [c for c in cells if c['config'] in conditions]
        unsafe = [c['cell_id'] for p in load_plans('all', allow_missing=True)
                  for c in p['cells'] if state(c) in
                  {'unknown_dispatch', 'invalid_attempt_log', 'invalid_response_log'}]
        if unsafe:
            write(OUT / 'dispatch_blocked.json', dict(checked_at=now(), reason='unknown or inconsistent prior dispatch',
                  cells=unsafe, api_called=False), replace=True)
            raise RuntimeError('Prior dispatch is unknown/inconsistent; inspect dispatch_blocked.json before any new calls')
        jobs = [c for c in cells if state(c) not in {'ok', 'transport_failure'}][:max_jobs]
        batch = now().replace(':', '').replace('.', '_') + f'_{os.getpid()}'
        batchfile = OUT / 'batches' / f'{batch}_pending.json'
        write(batchfile, dict(created_at=now(), phase=phase, max_jobs=max_jobs, workers=workers,
              prereg_sha256=sorted({p['prereg_sha256'] for p in plans}),
              request_plan_sha256={p['phase']: sha(plan_path(p['phase'])) for p in plans},
              cells=[dict(cell_id=c['cell_id'], cell_sha256=c['cell_sha256']) for c in jobs],
              planned=len(jobs), credentials_recorded=False))
        if not jobs:
            return dict(batch=batch, dispatched=0, status='no_pending_cells', summary=status(phase))
        config = read_runtime_config(env_file)
        key = config.get('VLM_API_KEY') or config.get('DASHSCOPE_API_KEY')
        endpoint = config.get('VLM_API_URL', '')
        if endpoint and not endpoint.endswith('/chat/completions'):
            endpoint = endpoint.rstrip('/') + '/chat/completions'
        if not key or endpoint != next(iter(endpoints)) or config.get('VLM_MODEL', GEN['model']) != GEN['model']:
            raise ValueError('Runtime key is missing or model/endpoint differs from frozen P')
        client = Client(endpoint, key)
        counts = collections.Counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(client.request, cell): cell for cell in jobs}
            for future in concurrent.futures.as_completed(futures):
                cell = futures[future]
                try:
                    result = future.result()
                except Exception as exc:
                    client.halt('runner_error')
                    result = 'runner_error'
                    write(OUT / 'runner_errors' / f"{batch}_{cell['cell_id']}.json",
                          dict(cell_id=cell['cell_id'], checked_at=now(), error_type=type(exc).__name__))
                counts[result] += 1
                write(OUT / 'checkpoint.json', dict(updated_at=now(), batch=batch,
                      planned=len(jobs), completed_futures=sum(counts.values()), counts=dict(counts),
                      reserved_cny=client.reserved / 1e6, stop_reason=client.reason), replace=True)
                if sum(counts.values()) % 10 == 0 or sum(counts.values()) == len(jobs):
                    print(json.dumps(dict(batch=batch, finished=sum(counts.values()), planned=len(jobs),
                                          counts=dict(counts), reserved_cny=client.reserved / 1e6)), flush=True)
        result = dict(batch=batch, completed_at=now(), planned=len(jobs), counts=dict(counts),
                      stop_reason=client.reason, summary=status(phase))
        write(OUT / 'batches' / f'{batch}_result.json', result)
        return result


def resource(phase='all'):
    plans = load_plans(phase, allow_missing=True)
    images = {p for plan in plans for c in plan['cells'] for p in c['images']}
    return dict(api_called=False, cpu_count=os.cpu_count(), default_workers=12, max_workers=12,
                requests_available=importlib.util.find_spec('requests') is not None,
                frozen_phases=[p['phase'] for p in plans], planned_cells=sum(len(p['cells']) for p in plans),
                unique_cached_images=len(images), cached_image_bytes=sum(Path(p).stat().st_size for p in images),
                disk_free_bytes=shutil.disk_usage(ROOT).free,
                per_attempt_reservation_cny=dict(test=reserve_microcny(GEN) / 1e6,
                  thinking=reserve_microcny(dict(GEN, enable_thinking=True)) / 1e6),
                default_thinking_tokens_upper=DEFAULT_THINKING_UPPER,
                thinking_budget_parameter_sent=False,
                budget_guard='rolling settled known + uncertain/in-flight worst-case exposure',
                budget_cny=30, prior_costs_included=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    freezing = sub.add_parser('freeze')
    freezing.add_argument('--phase', choices=(*PHASES, 'all'), default='test')
    freezing.add_argument('--prereg', type=Path, required=True)
    freezing.add_argument('--thinking-approved', action='store_true')
    for command in ('validate', 'status', 'resource'):
        item = sub.add_parser(command)
        item.add_argument('--phase', choices=(*PHASES, 'all'), default='all')
    running = sub.add_parser('run')
    running.add_argument('--phase', choices=(*PHASES, 'all'), default='test')
    running.add_argument('--max-jobs', type=int, required=True)
    running.add_argument('--workers', type=int, default=12)
    running.add_argument('--env-file', type=Path, default=ROOT / '.env.mainland')
    running.add_argument('--condition', action='append', choices=('no_bev', 'frames16', 'thinking'))
    args = parser.parse_args()
    if args.command == 'freeze':
        if 'thinking' in phases(args.phase) and not args.thinking_approved:
            raise RuntimeError('Explicit --thinking-approved is required before freezing thinking')
        result = [freeze_phase(p, args.prereg, args.thinking_approved) for p in phases(args.phase)]
    elif args.command == 'run':
        result = run(args.phase, args.max_jobs, args.workers, args.env_file, args.condition)
    else:
        result = globals()[args.command](args.phase)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
