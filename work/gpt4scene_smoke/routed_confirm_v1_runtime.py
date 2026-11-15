"""Resume the fixed five pilot cells, then only the registered size cells."""
import argparse
from collections import Counter
import importlib.util
import statistics

import routed_confirm_v1_inputs as i
import vsi_v1_scoring as scoring

# A private copy binds every path and budget to this experiment, including the HTTP engine.
spec = importlib.util.spec_from_file_location('_routed_confirm_transport', i.ROOT/'vsi_metric_confirm_v2_runtime.py')
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
base, engine = transport.base, transport.engine
PRIVATE = i.LOCAL/'runtime'
for module in (transport, base):
    module.inputs, module.OUT, module.LOCAL, module.PRIVATE = i, i.OUT, i.LOCAL, PRIVATE
engine.OUT, engine.BUDGET_MICROCNY = PRIVATE, i.BUDGET * 1_000_000


def published():
    if (i.OUT/'RUN_CLOSED.json').exists():
        raise ValueError('Run closed')
    i.verify_registration()
    for name in ('freeze.json','freeze.sha256'):
        i.committed(name)


base.require_preregistered = published


class Client(transport.Client):
    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self), budget_cny=i.BUDGET, prices=i.PRICES,
                    model=i.GEN['model'], scope='New routed_confirm_v1 pilot and formal attempts')


base.Client = Client


def pilot_gate():
    plan = i.load_plan('pilot', False)
    costs, bad, usage = [], [], []
    for c in plan['cells']:
        if engine.state(c) not in ('ok','transport_failure'):
            raise ValueError('Pilot incomplete')
        r = i.read(PRIVATE/'responses'/f'{c["cell_id"]}.json')
        known = transport.known_cost(c['config'], r.get('usage'))
        costs.append(known if known is not None else c['reserved_cost_microcny'])
        if known is not None:
            usage.append(r['usage'])
        if r['status'] != 'ok' or scoring.parsed_answer(r.get('answer') or '', c['question_type']) is None or r.get('finish_reason') != 'stop':
            bad.append(dict(cell=c['cell_id'], status=r['status'], finish_reason=r.get('finish_reason')))
    ledger = i.read(PRIVATE/'budget_ledger.json')
    n = len(i.load_plan('test', False)['cells'])
    estimated = n * statistics.mean(costs)/1e6 + ledger['budget_exposure_cny']
    result = dict(passed=bool(usage) and estimated <= 8, threshold_cny=8, pilot_cells=len(costs),
                  cells_with_usage=len(usage), invalid_or_truncated=bad, known_cny=ledger['known_settled_cny'],
                  uncertain_cny=ledger['uncertain_reserve_cny'], projected_total_cny=estimated,
                  mean_input=statistics.mean(u['prompt_tokens'] for u in usage) if usage else None,
                  mean_output=statistics.mean(u['completion_tokens'] for u in usage) if usage else None)
    i.save(i.OUT/'pilot_gate.json',result)
    i.text(i.OUT/'PILOT.md', '# 开发集尺寸题试跑\n\n'
           f'5 道开发题均使用冻结的 +L 输入。收到用量 {len(usage)} 格，解析、链路或截断异常 {len(bad)} 格。'
           f'平均输入/输出 token 为 {result["mean_input"]} / {result["mean_output"]}。'
           f'试跑已知 ¥{result["known_cny"]:.4f}，未知预留 ¥{result["uncertain_cny"]:.4f}。'
           f'含试跑及 221 格正式请求的整轮估价 ¥{estimated:.4f}，门槛 ¥8，'
           f'{"通过" if result["passed"] else "停止"}。\n')
    return result


def close():
    expected = {}
    for phase in ('pilot','test'):
        for c in i.load_plan(phase, False)['cells']:
            expected[c['cell_id']] = engine.state(c)
    starts = {p.name for p in (PRIVATE/'attempt_starts').glob('*.json')}
    attempts = {p.name for p in (PRIVATE/'attempts').glob('*.json')}
    responses = {p.stem for p in (PRIVATE/'responses').glob('*.json')}
    if starts != attempts or set(expected) != responses or not set(expected.values()).issubset({'ok','transport_failure'}):
        raise ValueError('Unsettled, missing or unexpected record: refuse scoring')
    ledger = i.read(PRIVATE/'budget_ledger.json')
    if ledger['inflight_attempts'] != 0 or ledger['budget_exposure_cny'] > i.BUDGET:
        raise ValueError('Budget ledger not settled')
    paths = [p for folder in ('attempt_starts','attempts','responses') for p in (PRIVATE/folder).glob('*.json')]
    refs = {str(p): i.sha(p) for p in sorted(paths)}
    i.save(i.OUT/'RUN_CLOSED.json',dict(cell_status=dict(Counter(expected.values())), attempts=len(attempts),
        known_cny=ledger['known_settled_cny'], uncertain_cny=ledger['uncertain_reserve_cny'], record_hashes=refs))


def run():
    if (i.OUT/'RUN_CLOSED.json').exists():
        return
    for phase in ('pilot','test'):
        if phase == 'test' and not pilot_gate()['passed']:
            raise SystemExit('Pilot budget gate stopped formal requests')
        while True:
            result = base.run(phase, max_questions=40)
            if result.get('stop_reason'):
                raise SystemExit('Request engine stopped: ' + result['stop_reason'])
            if result['complete']:
                break
    close()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('run','close'))
    args = p.parse_args()
    if args.action == 'run':
        run()
    else:
        close()
