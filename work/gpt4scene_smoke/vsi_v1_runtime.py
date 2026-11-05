"""Qwen-only VSI runner; reuse the factors/analysis_v2 HTTP, retry and budget engine.

Dataset-bearing request/response snapshots stay under ignored local_data.
Public exports retain every attempt and omit dataset question/prompt content.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
import json
from pathlib import Path
import subprocess
import threading
from urllib.parse import urlsplit

import vsi_v1_inputs as inputs
import vsi_v1_scoring as scoring

ROOT, OUT, LOCAL = inputs.ROOT, inputs.OUT, inputs.LOCAL
PRIVATE = LOCAL / 'runtime'
spec = importlib.util.spec_from_file_location('_vsi_request_engine', ROOT / 'analysis_v2_experiment.py')
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)
engine.OUT = PRIVATE
engine.BUDGET_MICROCNY = 40_000_000
engine.INPUT_UPPER = 16_000
engine.PHASES = ('pilot', 'test')
raw_write = engine.write


def write(path, value, replace=False):
    if isinstance(value, dict) and 'budget_cny' in value:
        value = dict(value, budget_cny=40)
    raw_write(path, value, replace=replace)


engine.write = write
read, sha = engine.read, engine.sha


def config():
    values = {}
    for line in (ROOT / '.env').read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        name, sep, value = line.removeprefix('export ').partition('=')
        if sep:
            values[name.strip()] = value.strip().strip('\"\'')
    endpoint = values.get('VLM_API_URL', '')
    if endpoint and not endpoint.endswith('/chat/completions'):
        endpoint = endpoint.rstrip('/') + '/chat/completions'
    parsed = urlsplit(endpoint)
    if parsed.scheme != 'https' or parsed.query or parsed.username or not (
        parsed.hostname == 'dashscope.aliyuncs.com' or (parsed.hostname or '').endswith('.cn-beijing.maas.aliyuncs.com')):
        raise ValueError('Qwen endpoint is not the registered Beijing service')
    if values.get('VLM_MODEL') != inputs.GEN['model'] or not values.get('DASHSCOPE_API_KEY'):
        raise ValueError('Missing Qwen configuration in .env')
    return endpoint, values['DASHSCOPE_API_KEY']


def require_preregistered():
    if subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).strip() != b'main':
        raise ValueError('Run requires main')
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256'):
        path = OUT / name
        for revision in ('HEAD','origin/main'):
            committed = subprocess.check_output(['git','show',f'{revision}:./results/vsi_v1/{name}'],cwd=ROOT)
            if path.read_bytes() != committed:
                raise ValueError('Preregistration is not committed and pushed')
    if sha(OUT/'PREREGISTRATION.md') != (OUT/'PREREGISTRATION.sha256').read_text().split()[0]:
        raise ValueError('Preregistration checksum changed')


class FrozenGuard:
    """Rehash changed files; cached SHA checks also bind inode, mtime and ctime."""
    def __init__(self, sources):
        self.sources, self.cache, self.lock = sources, {}, threading.Lock()

    def verify(self, images=()):
        with self.lock:
            for path, expected in (*self.sources.items(), *images):
                info = Path(path).stat()
                stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                if self.cache.get(path) != (stamp, expected):
                    if sha(path) != expected:
                        raise ValueError(f'Frozen source/input changed: {path}')
                    self.cache[path] = (stamp, expected)


class Client(engine.Client):
    def __init__(self, endpoint, key, guard):
        super().__init__(endpoint,key)
        self.guard = guard
        self.slots = threading.Condition()
        self.active = 0
        self.limit = 2 if (PRIVATE/'rate_limit.json').exists() else 4

    def budget_snapshot(self):
        return dict(super().budget_snapshot(), budget_cny=40, input_cny_per_million=1,
                    output_cny_per_million=10, model=inputs.GEN['model'])

    def admit(self, cell, number, request_file):
        self.guard.verify(zip(cell['images'],cell['image_sha256'],strict=True))
        with self.slots:
            self.slots.wait_for(lambda: self.stop.is_set() or self.active < self.limit)
            if self.stop.is_set():
                return None
            self.active += 1
        record = None
        try:
            record = super().admit(cell,number,request_file)
            return record
        finally:
            if record is None:
                self.release()

    def release(self):
        with self.slots:
            self.active -= 1
            self.slots.notify_all()

    def halt(self, reason):
        super().halt(reason)
        with self.slots:
            self.slots.notify_all()

    def settle(self, cell, number, record):
        try:
            body = record.get('response_json') or {}
            if record['status'] == 'ok' and isinstance(body,dict):
                if body.get('model') != inputs.GEN['model']:
                    self.halt('unexpected_model')
                if engine.known_usage_microcny(record.get('usage')) is None:
                    self.halt('missing_usage')
            if record.get('http_status') in (401,403):
                self.halt('api_access_denied')
            with self.slots:
                if record.get('http_status') == 429 and self.limit == 4:
                    self.limit = 2
                    write(PRIVATE/'rate_limit.json',dict(workers=2,at=engine.now(),cell_id=cell['cell_id']))
                    print('HTTP 429: concurrency reduced to 2',flush=True)
            super().settle(cell,number,record)
            known = engine.known_usage_microcny(record.get('usage'))
            if known is not None and known > cell['reserved_cost_microcny']:
                self.halt('usage_exceeds_reservation')
        finally:
            self.release()


def stage_counts(plan):
    return dict(Counter(engine.state(c) for c in plan['cells']))


def public_export():
    """Publication only uses this tree; no dataset or request text is copied."""
    target = OUT/'runtime'
    for folder in ('attempt_starts','attempts','batches','runner_errors'):
        for path in (PRIVATE/folder).glob('*.json'):
            inputs.save(target/folder/path.name,read(path))
    for path in (PRIVATE/'responses').glob('*.json'):
        row = read(path)
        public = {k:v for k,v in row.items() if k != 'prompt'}
        public['private_response_sha256'] = sha(path)
        inputs.save(target/'responses'/path.name,public)
    index = []
    for path in (PRIVATE/'requests').glob('*.json'):
        row = read(path)
        index.append({k:row[k] for k in ('cell_id','cell_sha256','request_body_sha256','request_bytes','content_order','endpoint')})
    target.mkdir(parents=True,exist_ok=True)
    # Mutable summaries are reconstructible from immutable attempt records.
    for name in ('budget_ledger.json','checkpoint.json','budget_stop.json','rate_limit.json','interrupted_cells.json'):
        path = PRIVATE/name
        if path.exists():
            (target/name).write_bytes(path.read_bytes())
    (target/'request_index.json').write_text(json.dumps(sorted(index,key=lambda x:x['cell_id']),indent=2)+'\n')


def run(stage, max_questions=50):
    with engine.runner_lock():
        require_preregistered()
        plan = inputs.load_plan(stage)
        if stage == 'test' and not read(OUT/'pilot_gate.json')['passed']:
            raise ValueError('Pilot gate did not pass')
        cells = plan['cells']
        unsafe = [c['cell_id'] for part in ('pilot','test') for c in inputs.load_plan(part,verify_images=False)['cells']
                  if engine.state(c) in ('unknown_dispatch','invalid_attempt_log','invalid_response_log')]
        if unsafe:
            write(PRIVATE/'interrupted_cells.json',dict(cells=unsafe,at=engine.now(),status='unknown_completion'),replace=True)
            public_export()
            raise RuntimeError('Unresolved prior dispatch; retained without automatic resend')
        pending = [c for c in cells if engine.state(c) not in ('ok','transport_failure')]
        identities = list(dict.fromkeys(c['qid'] for c in pending))[:max_questions]
        jobs = [c for c in pending if c['qid'] in set(identities)]
        if not jobs:
            public_export()
            return dict(complete=True,counts=stage_counts(plan),stop_reason=None)
        endpoint,key = config()
        if endpoint != plan['endpoint']:
            raise ValueError('Endpoint differs from frozen plan')
        guard_sources = dict(plan['sources'])
        for path in (LOCAL/f'{stage}_request_plan.json',OUT/f'{stage}_request_plan.json',OUT/f'{stage}_request_plan.sha256.json'):
            guard_sources[str(path)] = sha(path)
        client = Client(endpoint,key,FrozenGuard(guard_sources))
        batch = engine.now().replace(':','').replace('.','_')
        write(PRIVATE/'batches'/f'{batch}_start.json',dict(stage=stage,cells=[c['cell_id'] for c in jobs],workers=4))
        counts = Counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(client.request,c):c for c in jobs}
            for future in as_completed(futures):
                cell = futures[future]
                try:
                    status = future.result()
                except Exception as exc:
                    client.halt('runner_error')
                    write(PRIVATE/'runner_errors'/f'{batch}_{cell["cell_id"]}.json',dict(cell_id=cell['cell_id'],type=type(exc).__name__))
                    status = 'runner_error'
                counts[status] += 1
                write(PRIVATE/'checkpoint.json',dict(stage=stage,batch=batch,completed=sum(counts.values()),
                      planned=len(jobs),counts=dict(counts),stop_reason=client.reason),replace=True)
                if sum(counts.values()) % 10 == 0:
                    with client.lock:
                        snapshot = client.budget_snapshot()
                    print(json.dumps(dict(stage=stage,finished=sum(counts.values()),planned=len(jobs),
                           counts=dict(counts),known_cny=snapshot['known_settled_cny'])),flush=True)
        result = dict(stage=stage,counts=stage_counts(plan),stop_reason=client.reason,
                      budget=client.budget_snapshot(),complete=all(engine.state(c) in ('ok','transport_failure') for c in cells))
        write(PRIVATE/'batches'/f'{batch}_result.json',result)
        public_export()
        if client.reason:
            note = OUT/f'PAUSE_NOTE_{stage}_{batch}.md'
            note.write_text(f'# vsi_v1 暂停\n\n原因：{client.reason}。\n\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return result


def pilot_gate():
    plan = inputs.load_plan('pilot',verify_images=False)
    if any(engine.state(c) not in ('ok','transport_failure') for c in plan['cells']):
        raise ValueError('Pilot is not terminal')
    questions = {r['id']:r for r in read(LOCAL/'questions.json')['pilot']}
    grouped = {c:[] for c in inputs.CONDITIONS}
    projected = {c:[] for c in inputs.CONDITIONS}
    invalid = []
    for cell in plan['cells']:
        row = read(PRIVATE/'responses'/f'{cell["cell_id"]}.json')
        parsed = scoring.parsed_answer(row.get('answer') or '',cell['question_type'],questions[cell['qid']]['options'])
        if row['status'] != 'ok' or parsed is None:
            invalid.append(dict(cell_id=cell['cell_id'],status=row['status'],reason='transport_or_parse_failure'))
        if row.get('usage'):
            grouped[cell['config']].append(row)
        known = engine.known_usage_microcny(row.get('usage'))
        projected[cell['config']].append(known if known is not None else cell['reserved_cost_microcny'])
    ntest = len(read(OUT/'selection.json')['splits']['test'])
    cost = sum(ntest*sum(costs)/len(costs)/1e6 for costs in projected.values())
    ledger = read(PRIVATE/'budget_ledger.json')
    estimated_total = cost + ledger['known_settled_cny'] + ledger['completed_uncertain_reserve_cny']
    result = dict(passed=len(invalid)<=5 and estimated_total<=35,
                  invalid=len(invalid),total=100,invalid_rate=len(invalid)/100,invalid_cells=invalid,
                  projected_test_cny=cost,projected_total_cny=estimated_total,
                  threshold_cny=35,budget_cny=40,
                  conditions={c:dict(n=len(rows),mean_prompt_tokens=sum(r['usage']['prompt_tokens'] for r in rows)/len(rows) if rows else None,
                                  mean_completion_tokens=sum(r['usage']['completion_tokens'] for r in rows)/len(rows) if rows else None) for c,rows in grouped.items()})
    inputs.save(OUT/'pilot_gate.json',result)
    lines=['# vsi_v1 试跑','',f'100格中解析/链路失败 {len(invalid)} 格（{len(invalid)}%）；门槛为最多5%。',
           f'正式测试估价 ¥{cost:.4f}；计入试跑已知费用和未知预留后预计总占用 ¥{estimated_total:.4f}，门槛¥35。',
           f'试跑门槛：{"通过" if result["passed"] else "未通过，停止正式调用"}。','',
           '| 条件 | 有用量格数 | 平均输入token | 平均输出token |','|---|---:|---:|---:|']
    for c,r in result['conditions'].items():
        lines.append(f'| {c} | {r["n"]} | {r["mean_prompt_tokens"]} | {r["mean_completion_tokens"]} |')
    if invalid:
        lines += ['', '失败格：'] + [f'- {r["cell_id"]}: {r["status"]} / {r["reason"]}' for r in invalid]
    with (OUT/'PILOT.md').open('x') as stream:
        stream.write('\n'.join(lines)+'\n')
    return result


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=('pilot','test','gate'))
    p.add_argument('--max-questions',type=int,default=50)
    args=p.parse_args()
    if args.stage == 'gate':
        result=pilot_gate()
        raise SystemExit(0 if result['passed'] else 3)
    result=run(args.stage,args.max_questions)
    raise SystemExit(2 if result.get('stop_reason') else 0)
