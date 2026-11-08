"""Two-model adapter to the unchanged VSI request/retry/checkpoint engine."""
import argparse
import importlib.util
import json
import signal
import subprocess

import vsi_objlist_v1_inputs as inputs
import vsi_v2_runtime as prior
import vsi_v1_scoring as scoring

ROOT, OUT, LOCAL = inputs.ROOT, inputs.OUT, inputs.LOCAL
PRIVATE = LOCAL / 'runtime'
spec = importlib.util.spec_from_file_location('_vsi_objlist_original_runtime', ROOT / 'vsi_v1_runtime.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.ROOT, base.OUT, base.LOCAL, base.PRIVATE = ROOT, OUT, LOCAL, PRIVATE
base.inputs = inputs
engine = base.engine
engine.OUT, engine.BUDGET_MICROCNY, engine.INPUT_UPPER = PRIVATE, 38_000_000, 32000
read, sha, config = inputs.read, inputs.sha, prior.config
base.config = config
FrozenGuard = base.FrozenGuard
active_client = None


def known_cost(config_name, usage):
    model = config_name.split('_')[0]
    if model not in inputs.PRICES:
        raise ValueError('Unknown model in cost record')
    if not isinstance(usage, dict):
        return None
    a, b = usage.get('prompt_tokens'), usage.get('completion_tokens')
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in (a, b)):
        return None
    pi, po = inputs.PRICES[model]
    return a * pi + b * po


def settlement(record, reserve):
    known = known_cost(record['config'], record.get('usage'))
    if known is None:
        return 0, reserve
    return (known, 0) if record['status'] == 'ok' else (known, max(0, reserve - known))


engine.settlement = settlement


def write(path, value, replace=False):
    if isinstance(value, dict) and 'budget_cny' in value:
        value = dict(value, budget_cny=38)
    base.raw_write(path, value, replace=replace)


base.write = engine.write = write


def require_preregistered():
    if (OUT / 'RUN_CLOSED.json').exists():
        raise ValueError('Run closed; no further requests allowed')
    if subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT).strip() != b'main':
        raise ValueError('Requires main')
    for name in ('PREREGISTRATION.md', 'PREREGISTRATION.sha256'):
        for revision in ('HEAD', 'origin/main'):
            body = subprocess.check_output(['git', 'show', f'{revision}:./results/vsi_objlist_v1/{name}'], cwd=ROOT)
            if body != (OUT / name).read_bytes():
                raise ValueError('Preregistration not committed/pushed or changed')
    if sha(OUT / 'PREREGISTRATION.md') != (OUT / 'PREREGISTRATION.sha256').read_text().split()[0]:
        raise ValueError('Preregistration hash changed')


base.require_preregistered = require_preregistered


class Client(base.Client):
    def __init__(self, *args):
        super().__init__(*args)
        global active_client
        active_client = self

    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self), budget_cny=38, prices=inputs.PRICES,
                    scope='new vsi_objlist_v1 attempts only; historical controls not charged again')

    def settle(self, cell, number, record):
        try:
            body = record.get('response_json') or {}
            if record['status'] == 'ok':
                if body.get('model') != cell['generation']['model']:
                    self.halt('unexpected_model')
                if known_cost(cell['config'], record.get('usage')) is None:
                    self.halt('missing_usage')
                if record.get('reasoning_content'):
                    self.halt('unexpected_thinking_content')
            if record.get('http_status') in (401, 403):
                self.halt('api_access_denied')
            with self.slots:
                if record.get('http_status') == 429 and self.limit == 4:
                    self.limit = 2
                    write(PRIVATE / 'rate_limit.json', dict(workers=2, at=engine.now(), cell_id=cell['cell_id']))
                    print('HTTP 429: concurrency reduced to 2', flush=True)
            engine.Client.settle(self, cell, number, record)
            known = known_cost(cell['config'], record.get('usage'))
            if known is not None and known > cell['reserved_cost_microcny']:
                self.halt('usage_exceeds_reservation')
        finally:
            self.release()


base.Client = Client
stage_counts, public_export = base.stage_counts, base.public_export


def terminal(plan):
    return all(engine.state(c) in ('ok', 'transport_failure') for c in plan['cells'])


def run(stage, max_questions=50):
    if stage not in ('pilot', 'stage1', 'stage2'):
        raise ValueError('Dispatch only a registered phase')
    if stage != 'pilot':
        gate = read(OUT / 'pilot_gate.json')
        if not gate['passed']:
            raise ValueError('Pilot gate did not pass')
        if stage == 'stage2':
            if not gate['stage2_allowed'] or not terminal(inputs.load_plan('stage1', False)):
                raise ValueError('Stage2 not authorized by fixed pilot gate/priority')
    return base.run(stage, max_questions)


def assess_gate(rows, cells, questions, exposure):
    groups = {m + '_' + a: [] for m in inputs.MODELS for a in inputs.ARMS}
    invalid = []
    for c, row in zip(cells, rows, strict=True):
        parsed = scoring.parsed_answer(row.get('answer') or '', c['question_type'], questions[c['qid']]['options'])
        if row['status'] != 'ok' or parsed is None or row.get('finish_reason') != 'stop':
            invalid.append(dict(cell_id=c['cell_id'], status=row['status'], parse_valid=parsed is not None,
                                finish_reason=row.get('finish_reason')))
        if known_cost(c['config'], row.get('usage')) is not None:
            groups[c['config']].append(row)
    conditions = {}
    for name, group in groups.items():
        conditions[name] = dict(n_usage=len(group),
            mean_prompt_tokens=sum(x['usage']['prompt_tokens'] for x in group) / len(group) if group else None,
            mean_completion_tokens=sum(x['usage']['completion_tokens'] for x in group) / len(group) if group else None,
            projected_570_cny=570 * sum(known_cost(name, x['usage']) for x in group) / len(group) / 1e6 if group else None)
    if any(x['n_usage'] == 0 for x in conditions.values()):
        p1 = p2 = None
    else:
        p1 = sum(conditions[m + '_' + a]['projected_570_cny'] for m, a in inputs.ORDER1)
        p2 = sum(conditions[m + '_' + a]['projected_570_cny'] for m, a in inputs.ORDER2)
    valid = len(invalid) / len(cells) <= .05
    return dict(passed=valid and p1 is not None and exposure + p1 <= 38,
                stage2_allowed=valid and p1 is not None and exposure + p1 + p2 <= 38,
                invalid=len(invalid), total=len(cells), invalid_rate=len(invalid) / len(cells), invalid_cells=invalid,
                conditions=conditions, projected_stage1_cny=p1, projected_stage2_cny=p2,
                pilot_exposure_cny=exposure, budget_cny=38,
                projected_total_cny=exposure + p1 + p2 if p1 is not None else None,
                estimate_basis='known usage only; current pilot unknown reserves separately included in exposure')


def pilot_gate():
    plan = inputs.load_plan('pilot', False)
    if len(plan['cells']) != 60 or not terminal(plan):
        raise ValueError('All 60 pilot cells must terminate')
    questions = {x['id']: x for x in read(LOCAL / 'questions.json')['pilot']}
    rows = [read(PRIVATE / 'responses' / (c['cell_id'] + '.json')) for c in plan['cells']]
    ledger = read(PRIVATE / 'budget_ledger.json')
    result = assess_gate(rows, plan['cells'], questions, ledger['budget_exposure_cny'])
    result['returned_models'] = sorted({read(p)['response_json']['model'] for p in (PRIVATE / 'attempts').glob('*.json')
        if isinstance(read(p).get('response_json'), dict) and read(p)['response_json'].get('model')})
    inputs.save(OUT / 'pilot_gate.json', result)
    lines = ['# vsi_objlist_v1 试跑', '',
        f'60格中解析/链路/截断异常 {result["invalid"]} 格；门槛不超过5%。不读取参考答案，不计算试跑正确率。',
        f'阶段1预计¥{result["projected_stage1_cny"]}；阶段2预计¥{result["projected_stage2_cny"]}；含试跑当前预算占用的整轮预计¥{result["projected_total_cny"]}。',
        f'试跑预算占用¥{result["pilot_exposure_cny"]:.6f}；硬上限¥38。阶段1通过：{result["passed"]}；阶段2允许：{result["stage2_allowed"]}。', '',
        '| 模型/条件 | 有usage格数 | 平均输入token | 平均输出token | 570题估价元 |', '|---|---:|---:|---:|---:|']
    for name, row in result['conditions'].items():
        lines.append(f'| {name} | {row["n_usage"]} | {row["mean_prompt_tokens"]} | {row["mean_completion_tokens"]} | {row["projected_570_cny"]} |')
    lines += ['', '返回model：' + ', '.join(result['returned_models']),
        '估算使用北京标准价：qwen3-vl-plus输入¥1/百万、输出¥10/百万；qwen3.6-plus输入¥2/百万、输出¥12/百万。未假定缓存或免费额度。',
        '阶段估计只使用已知usage均值；试跑未知费用仍完整预留，后续每次重试再次预留。估价不等于控制台实际扣费。']
    lines += ['- ' + json.dumps(x, ensure_ascii=False) for x in result['invalid_cells']]
    inputs.text(OUT / 'PILOT.md', '\n'.join(lines) + '\n')
    return result


def stop_handler(signum, frame):
    if active_client is not None:
        active_client.halt('signal_' + str(signum))
        print('Stop dispatch; draining active requests before checkpoint.', flush=True)
    else:
        raise SystemExit(128 + signum)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=('pilot', 'stage1', 'stage2', 'gate'))
    p.add_argument('--max-questions', type=int, default=50)
    a = p.parse_args()
    if a.stage == 'gate':
        raise SystemExit(0 if pilot_gate()['passed'] else 3)
    result = run(a.stage, a.max_questions)
    raise SystemExit(2 if result.get('stop_reason') else 0)
