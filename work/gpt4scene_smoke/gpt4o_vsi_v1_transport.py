"""Durable, rate-aware Chat Completions transport. Only the staged workflow calls run_cells."""
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import tempfile
import threading
import time

import requests
import gpt4o_v1_runner as scanqa

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_vsi_v1'
NANOS = 10**9
CAPS = {'A': 32 * NANOS, 'B': 26 * NANOS}
TOTAL_CAP = 58 * NANOS
MODEL = 'gpt-4o-2024-08-06'
SNAPSHOT = 'budget_ledger.json'


class BudgetStop(RuntimeError):
    pass


class InterruptedRun(RuntimeError):
    pass


class RateLimitStop(RuntimeError):
    """Unusable API access or a model/account change requiring review."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def _read(path):
    return json.loads(path.read_bytes())


def _write(path, value, *, replace=False):
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data.encode())
            stream.flush()
            os.fsync(stream.fileno())
            if replace:
                os.replace(tmp, path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def identity(cell_id, protocol, namespace):
    if protocol not in ('original', 'numeric') or namespace not in ('main', 'probe'):
        raise ValueError('Unknown GPT-4o protocol or namespace')
    if not re.fullmatch(r'[a-zA-Z0-9._+-]+', str(cell_id)):
        raise ValueError('Invalid cell identifier')
    return f'{namespace}__{protocol}__{cell_id}'


def get_response(cell_id, protocol, namespace='main'):
    path = OUT / 'runtime/responses' / (identity(cell_id, protocol, namespace) + '.json')
    return _read(path) if path.exists() else None


def reserve_tokens(cell, protocol):
    # Budget upper bound from gpt4o_v1, allowing upscaling even for a 512px image.
    image_upper = sum(scanqa.image_upper(str(ROOT / path), sha)
                      for path, sha in zip(cell['images'], cell['image_sha256'], strict=True))
    prompt_upper = len(cell['prompt'].encode()) + (128 if protocol == 'numeric' else 0) + 512
    # TPM admission uses pilot-scale high-detail tokens. Header feedback and the
    # trailing window below take precedence as observations become available.
    estimate = 255 * len(cell['images']) + prompt_upper + 256
    return scanqa.cost_nanos(dict(prompt_tokens=image_upper+prompt_upper, completion_tokens=256)), estimate


class Ledger:
    def __init__(self):
        self.starts = {p.stem: _read(p) for p in (OUT/'runtime/attempt_starts').glob('*.json')}
        self.records = {p.stem: _read(p) for p in (OUT/'runtime/attempts').glob('*.json')}
        if self.records.keys() - self.starts.keys():
            raise RuntimeError('Attempt receipt without durable dispatch')
        self.history = defaultdict(list)
        for name, record in sorted(self.records.items()):
            if record['request_body_sha256'] != self.starts[name]['request_body_sha256']:
                raise RuntimeError('Stored attempt body digest mismatch')
            self.history[record['identity']].append(record)
        for records in self.history.values():
            records.sort(key=lambda item: item['attempt'])

    def snapshot(self):
        parts = {}
        for part, cap in CAPS.items():
            known = unknown = inflight = count = 0
            for name, start in self.starts.items():
                if start['part'] != part:
                    continue
                count += 1
                record = self.records.get(name)
                if record is None:
                    inflight += start['reserve_nanos']
                elif (cost := scanqa.cost_nanos(record['usage'])) is None:
                    unknown += start['reserve_nanos']
                else:
                    known += cost
            parts[part] = dict(cap_usd=cap/NANOS, known_usd=known/NANOS, unknown_usd=unknown/NANOS,
                               inflight_usd=inflight/NANOS, exposure_usd=(known+unknown+inflight)/NANOS,
                               exposure_nanos=known+unknown+inflight, attempt_count=count)
        total = {k: sum(p[k] for p in parts.values()) for k in parts['A']}
        return dict(input_usd_per_million=2.5, output_usd_per_million=10.0,
                    cached_input_usd_per_million=2.5, parts=parts, total=total)

    def save(self):
        _write(OUT/SNAPSHOT, self.snapshot(), replace=True)

    def can_admit(self, part, reservation):
        ledger = self.snapshot()
        return (ledger['parts'][part]['exposure_nanos'] + reservation <= CAPS[part]
                and ledger['total']['exposure_nanos'] + reservation <= TOTAL_CAP)

    def reached_cap(self, part):
        # Wait for outstanding reservations to settle. Only irrevocable costs
        # stop the whole run when they exactly reach a cap.
        totals = self.snapshot()
        for heading, cap in [(totals['parts'][part], CAPS[part]), (totals['total'], TOTAL_CAP)]:
            held = round(heading['inflight_usd'] * NANOS)
            if heading['exposure_nanos'] - held >= cap:
                return True
        return False

    def start(self, cell, key, part, protocol, namespace, reserve, rate_estimate, body_hash):
        number = len(self.history[key])+1
        name = f'{key}__{number:02d}'
        start = dict(cell_id=cell['cell_id'], qid=cell['qid'], part=part, protocol=protocol,
                     namespace=namespace, identity=key, attempt=number, request_body_sha256=body_hash,
                     started_at=now(), reserve_nanos=reserve, rate_estimate_tokens=rate_estimate)
        _write(OUT/'runtime/attempt_starts'/f'{name}.json', start)
        self.starts[name] = start
        self.save()
        return name

    def settle(self, name, result):
        record = dict(self.starts[name], **result, completed_at=now())
        _write(OUT/'runtime/attempts'/f'{name}.json', record)
        self.records[name] = record
        self.history[record['identity']].append(record)
        self.save()
        return record

    def recover(self):
        for name in sorted(self.starts.keys() - self.records.keys()):
            detail = self.starts[name]
            path = OUT/'runtime/interruptions'/f'{name}.json'
            if not path.exists():
                _write(path, dict(detail, detected_at=now(), state='unknown_completion'))
            self.settle(name, empty_result('unknown_completion'))


def ledger_snapshot():
    return Ledger().snapshot()


def reset_seconds(raw):
    """Duration headers such as 1m2.340s, 75ms, or Retry-After seconds/HTTP-date."""
    raw = str(raw or '').strip()
    try:
        value = float(raw)
        return max(0., value) if math.isfinite(value) else 0.
    except ValueError:
        pass
    matches = re.findall(r'(\d+(?:\.\d+)?)(ms|s|m|h|d)', raw)
    if matches and ''.join(n+u for n,u in matches) == raw:
        factor = dict(ms=.001,s=1,m=60,h=3600,d=86400)
        return sum(float(n)*factor[u] for n,u in matches)
    try:
        return max(0., parsedate_to_datetime(raw).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 0.


class Pacer:
    """Bound a rolling minute of estimates and respect more restrictive response headers."""
    def __init__(self):
        self.workers = 1
        self.minute = deque()
        self.limits = {}
        self.remaining = {}
        self.deadlines = {}
        self.server_wait = 0.
        self.observed_ratio = 1.

    def estimate(self, request_tokens):
        return math.ceil(request_tokens*self.observed_ratio)

    def delay(self, ts, tokens):
        while self.minute and ts-self.minute[0][0] >= 60:
            self.minute.popleft()
        deadline = self.server_wait
        for kind, amount, consumed in [('requests',1,len(self.minute)),('tokens',tokens,sum(v for _,v in self.minute))]:
            limit = self.limits.get(kind)
            if limit and self.minute and consumed+amount > limit:
                deadline = max(deadline, self.minute[0][0]+60)
            if kind in self.remaining and self.remaining[kind] < amount:
                deadline = max(deadline, self.deadlines.get(kind,0.))
        return max(0.,deadline-ts)

    def dispatch(self, ts, tokens):
        self.minute.append((ts,tokens))
        for kind,amount in [('requests',1),('tokens',tokens)]:
            if kind in self.remaining:
                self.remaining[kind] = max(0,self.remaining[kind]-amount)

    def observe(self, record, ts, pending):
        headers = record['ratelimit_headers']
        inflight = [v for v in pending]
        for kind in ('requests','tokens'):
            try:
                limit = int(headers[f'x-ratelimit-limit-{kind}'])
                if limit>0:
                    self.limits[kind]=limit
            except (KeyError,ValueError):
                pass
            try:
                remaining = int(headers[f'x-ratelimit-remaining-{kind}'])
            except (KeyError,ValueError):
                continue
            self.remaining[kind] = max(0,remaining-(len(inflight) if kind=='requests' else sum(inflight)))
            self.deadlines[kind] = ts+(reset_seconds(headers.get(f'x-ratelimit-reset-{kind}')) or 60.)
        if record['status']=='ok':
            prompt=(record['usage'] or {}).get('prompt_tokens',0)
            if prompt:
                self.observed_ratio=max(self.observed_ratio,prompt/record['rate_estimate_tokens'])
        if record['http_status']==429:
            self.workers=1
            self.server_wait=max(self.server_wait,ts+retry_delay(record))
        elif record['status']=='ok' and 'tokens' in self.limits:
            effective_tokens=self.estimate(record['rate_estimate_tokens'])
            self.workers=min(4,self.workers+1,max(1,self.limits['tokens']//effective_tokens),
                             max(1,self.remaining.get('tokens',effective_tokens)//effective_tokens+1),
                             max(1,self.limits.get('requests',4)))


def empty_result(error):
    return dict(status='transport_failure', error=error, error_code=None, http_status=None, response_id=None,
                model=None, system_fingerprint=None, usage=None, finish_reason=None, answer='',
                refusal=None, ratelimit_headers={}, retry_after=None, retry_class=None)


def transmit(body, key):
    try:
        reply=requests.post(scanqa.API, headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},
                            data=body, timeout=(20,180), allow_redirects=False)
    except requests.RequestException as exc:
        result=empty_result(type(exc).__name__)
        if isinstance(exc,(requests.Timeout,requests.ConnectionError,requests.exceptions.ChunkedEncodingError)):
            result['retry_class']='server'
        return result

    def safe(text):
        return scanqa._KEY_LIKE.sub('[REDACTED]',text.replace(key,'[REDACTED]'))
    text=safe(reply.text)
    try:
        obj=json.loads(text)
        if not isinstance(obj,dict): obj={}
    except ValueError:
        obj={}
    fields=empty_result(None)
    code=reply.status_code
    error=obj.get('error') or {}
    if not isinstance(error,dict): error={}
    headers={name.lower():safe(str(value)) for name,value in reply.headers.items()}
    choices=obj.get('choices') or []
    choice=choices[0] if isinstance(choices,list) and choices and isinstance(choices[0],dict) else {}
    message=choice.get('message') or {}
    if not isinstance(message,dict): message={}
    fields.update(http_status=code,error=error.get('message'),error_code=error.get('code'),
                  model=obj.get('model'),system_fingerprint=obj.get('system_fingerprint'),response_id=obj.get('id'),
                  usage=obj.get('usage'),finish_reason=choice.get('finish_reason'),refusal=message.get('refusal'),
                  answer=message.get('content') or '',ratelimit_headers={k:v for k,v in headers.items() if k.startswith('x-ratelimit-')},
                  retry_after=headers.get('retry-after'),response_text=text)
    if code==200:
        if choice:
            fields['status']='ok'
        else:
            fields['error']='Missing response choice'
    elif fields['error_code'] in ('content_filter','content_policy_violation'):
        fields.update(status='ok',refusal=fields['error'] or 'content_filter',finish_reason='content_filter')
    elif code==429 and fields['error_code']!='insufficient_quota':
        fields['retry_class']='rate'
    elif 500<=code<600:
        fields['retry_class']='server'
    return fields


def retry_delay(record):
    backoff=min(60.,2.**(record['attempt']-1))
    if record['retry_class']=='rate':
        return reset_seconds(record['retry_after']) or backoff
    return backoff


def may_retry(history, namespace):
    record=history[-1]
    category=record['retry_class']
    limit={'rate':8,'server':6}.get(category,0)
    return (namespace!='probe' and bool(limit) and
            sum(r['retry_class']==category for r in history)<=limit)


def explicit_tpm_shortfall(record):
    if record['http_status'] != 429:
        return False
    message = str(record.get('error') or '').lower()
    if not ('tpm' in message or 'tokens per min' in message):
        return False
    limit = re.search(r'\blimit\s*[:=]?\s*([\d,]+)', message)
    size = re.search(r'\brequested\s*[:=]?\s*([\d,]+)', message)
    if limit and size:
        return int(size[1].replace(',', '')) > int(limit[1].replace(',', ''))
    return False


def terminal_data(record):
    fields = {k: v for k,v in record.items() if k != 'response_text'}
    fields['attempts'] = fields['attempt']
    return fields


def finish(record):
    path = OUT/'runtime/responses'/(record['identity']+'.json')
    if not path.exists():
        _write(path, terminal_data(record))


@contextmanager
def own_runner():
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/'.transport.lock').open('a+') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('An active GPT-4o VSI runner owns the dispatch lock') from None
        stop=threading.Event()
        before={}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT,signal.SIGTERM):
                before[sig]=signal.signal(sig,lambda *_:stop.set())
        try:
            yield stop
        finally:
            for sig,handler in before.items():
                signal.signal(sig,handler)


def _pause(reason, ledger):
    path=OUT/'PAUSE_NOTE.md'
    previous=path.read_text() if path.exists() else '# GPT-4o VSI pauses\n'
    snap=ledger.snapshot()['total']
    _write(path, previous+f"\n{now()} {reason}. Known ${snap['known_usd']:.6f}, unknown reserve "
           f"${snap['unknown_usd']:.6f}, exposure ${snap['exposure_usd']:.6f}.\n",replace=True)


def run_cells(cells, part, protocol, *, namespace='main', on_checkpoint=None):
    """Use the durable cell identities in input order. No network is used by offline preparation."""
    if part not in CAPS: raise ValueError('Budget part must be A or B')
    cells=list(cells)
    keys=[identity(c['cell_id'],protocol,namespace) for c in cells]
    if len(set(keys))!=len(keys): raise ValueError('Duplicate cell in stage')
    with own_runner() as stop:
        return _run(cells,keys,part,protocol,namespace,on_checkpoint,stop)


def _run(cells,keys,part,protocol,namespace,on_checkpoint,stop):
    from gpt4o_vsi_v1_inputs import body_bytes
    ledger=Ledger()
    ledger.recover()
    queue=deque()
    completed={}
    for cell,key in zip(cells,keys,strict=True):
        digest=cell['body_sha256'][protocol]
        history=ledger.history[key]
        if any(r['request_body_sha256']!=digest for r in history):
            raise RuntimeError('Checkpoint differs from frozen request')
        if history and not may_retry(history,namespace):
            finish(history[-1])
        result=get_response(cell['cell_id'],protocol,namespace)
        if result:
            if not history or may_retry(history, namespace) or result != terminal_data(history[-1]):
                raise RuntimeError('Invalid terminal checkpoint')
            completed[key]=result
        else:
            queue.append((key,cell))
    if not queue:
        return [completed[k] for k in keys]

    secret=scanqa.api_key()
    pacer=Pacer()
    pending={}
    halt=None
    received=0
    # On resume respect server cooldown on previous attempts as well.
    history=sorted(ledger.records.values(),key=lambda r:r['completed_at'])
    utc_now=datetime.now(timezone.utc)
    mono=time.monotonic()
    for record in history:
        age=(utc_now-datetime.fromisoformat(record['completed_at'])).total_seconds()
        if age<60 or (record['http_status']==429 and age<retry_delay(record)):
            pacer.dispatch(mono-age,record['rate_estimate_tokens'])
            pacer.observe(record,mono-age,[])
    with ThreadPoolExecutor(max_workers=4) as pool:
        while queue or pending:
            if stop.is_set() and halt is None:
                halt=InterruptedRun('Graceful stop requested')
            if not halt and queue and len(pending)<pacer.workers:
                key,cell=queue[0]
                try:
                    reserve,rate=reserve_tokens(cell,protocol)
                except Exception as exc:
                    halt = exc
                    continue
                ts=time.monotonic()
                rate_bound=pacer.estimate(rate)
                delay=pacer.delay(ts,rate_bound)
                older=ledger.history[key]
                if older:
                    elapsed=(datetime.now(timezone.utc)-datetime.fromisoformat(older[-1]['completed_at'])).total_seconds()
                    delay=max(delay,retry_delay(older[-1])-elapsed)
                if not ledger.can_admit(part,reserve):
                    if not pending:
                        halt=BudgetStop(f'{part} or total budget would exceed limit on next dispatch')
                elif delay<=0:
                    try:
                        body = body_bytes(cell, protocol)
                        digest = hashlib.sha256(body).hexdigest()
                        if digest != cell['body_sha256'][protocol]:
                            raise RuntimeError('Frozen body SHA256 mismatch')
                    except Exception as exc:
                        # Another worker may have already received a billable response.
                        halt = exc
                        continue
                    if stop.is_set(): continue
                    name=ledger.start(cell,key,part,protocol,namespace,reserve,rate,digest)
                    pacer.dispatch(time.monotonic(),rate_bound)
                    queue.popleft()
                    pending[pool.submit(transmit,body,secret)]=(name,key,cell,rate_bound)
                    continue
                elif not pending:
                    stop.wait(min(delay,2.))
                    continue
            if not pending:
                break
            ready,_=wait(pending,timeout=1.,return_when=FIRST_COMPLETED)
            for future in ready:
                name,key,cell,_=pending.pop(future)
                try:
                    reply = future.result()
                except Exception as exc:
                    reply = empty_result('unknown_completion_' + type(exc).__name__)
                    halt = InterruptedRun('Unexpected transport error. See attempt receipt.')
                result = ledger.settle(name, reply)
                pacer.observe(result,time.monotonic(),[v[3] for v in pending.values()])
                if may_retry(ledger.history[key],namespace):
                    queue.appendleft((key,cell))
                else:
                    finish(result)
                    completed[key]=get_response(cell['cell_id'],protocol,namespace)
                    received+=1
                if (result['http_status'] in (401,403,404) or result['error_code']=='insufficient_quota' or
                        (result['http_status']==200 and result['model']!=MODEL)):
                    if namespace!='probe':
                        halt=RateLimitStop('API access, quota or snapshot mismatch; see attempt receipt')
                if namespace != 'probe' and explicit_tpm_shortfall(result):
                    halt = RateLimitStop('Provider reports this single request exceeds the TPM limit')
                if ledger.reached_cap(part):
                    halt=BudgetStop(f'{part} or total budget cap reached')
                if received>=100:
                    checkpoint(ledger,part,protocol,namespace)
                    if on_checkpoint:
                        try:
                            on_checkpoint()
                        except Exception:
                            halt = InterruptedRun('Checkpoint publisher failed')

                    received=0
    ledger.save()
    checkpoint(ledger,part,protocol,namespace)
    if halt:
        _pause(str(halt),ledger)
        raise halt
    return [completed[k] for k in keys]


def checkpoint(ledger,part,protocol,namespace):
    path=OUT/'runtime/checkpoints'/f"{time.time_ns()}_{part}_{protocol}_{namespace}.json"
    _write(path,dict(at=now(),part=part,protocol=protocol,namespace=namespace,
                     terminal_count=sum(1 for _ in (OUT/'runtime/responses').glob('*.json')),
                     budget=ledger.snapshot()))
