"""Isolated q3 checkpoint runner using the original transport and an eight-yuan budget."""
import statistics

import routed_confirm_q3_v1_inputs as i
import vsi_v1_scoring as scoring

runner = i.private_module('routed_confirm_v1_runtime')
transport, base, engine = runner.transport, runner.base, runner.engine
PRIVATE = i.LOCAL/'runtime'
runner.i, runner.PRIVATE = i, PRIVATE
for module in (transport,base):
    module.inputs, module.OUT, module.LOCAL, module.PRIVATE = i, i.OUT, i.LOCAL, PRIVATE
engine.OUT, engine.BUDGET_MICROCNY = PRIVATE, i.BUDGET*1_000_000


class Client(transport.Client):
    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self),budget_cny=i.BUDGET,prices=i.PRICES,
                    model=i.GEN['model'],scope='Only new routed_confirm_q3_v1 pilot and formal attempts')


base.Client = Client
base.require_preregistered = runner.published


def assess(samples, pilot_known_microcny, pilot_uncertain_microcny, formal_count):
    if len(samples)!=5:
        raise ValueError('The gate requires five development questions')
    failures, truncated, costs, usage = [], [], [], []
    for c,response in samples:
        if response['status']!='ok' or scoring.parsed_answer(response.get('answer') or '',c['question_type']) is None:
            failures.append(c['cell_id'])
        if response.get('finish_reason')=='length':
            truncated.append(c['cell_id'])
        charge = transport.known_cost(c['config'],response.get('usage'))
        costs.append(c['reserved_cost_microcny'] if charge is None else charge)
        if charge is not None:
            usage.append(response['usage'])
    estimate = (formal_count*statistics.mean(costs)+pilot_known_microcny+pilot_uncertain_microcny)/1e6
    rate = len(failures)/len(samples)
    return dict(passed=rate<=.05 and estimate<=6,threshold_cny=6,parse_failure_limit=.05,failed_fraction=rate,
                pilot_cells=len(samples),formal_cells=formal_count,failed_parse_or_transport=failures,truncated=truncated,
                cells_with_usage=len(usage),mean_input=statistics.mean(u['prompt_tokens'] for u in usage) if usage else None,
                mean_output=statistics.mean(u['completion_tokens'] for u in usage) if usage else None,
                known_cny=pilot_known_microcny/1e6,uncertain_cny=pilot_uncertain_microcny/1e6,projected_total_cny=estimate)


def pilot_gate():
    pilot = i.load_plan('pilot',False)['cells']
    samples = []
    for c in pilot:
        if engine.state(c) not in ('ok','transport_failure'):
            raise ValueError('Pilot incomplete')
        samples.append((c,i.read(PRIVATE/'responses'/f'{c["cell_id"]}.json')))
    # Only settled pilot attempts enter this estimate, including any retry. Replaying
    # the gate from a later checkpoint produces the exact same value.
    attempts=[i.read(p) for p in (PRIVATE/'attempts').glob('pilot_*.json')]
    known=sum(r['settled_known_microcny'] for r in attempts)
    uncertain=sum(r['uncertain_reserve_microcny'] for r in attempts)
    result=assess(samples,known,uncertain,len(i.load_plan('test',False)['cells']))
    i.save(i.OUT/'pilot_gate.json',result)
    i.text(i.OUT/'PILOT.md','# q3 开发集试跑\n\n'
        f'5 个尺寸题 +L 请求，{result["cells_with_usage"]} 格返回用量。解析或链路失败 {len(result["failed_parse_or_transport"])} 格，'
        f'截断 {len(result["truncated"])} 格。平均输入和输出 token 分别为 {result["mean_input"]}、{result["mean_output"]}。'
        f'试跑已知 ¥{known/1e6:.4f}，未知预留 ¥{uncertain/1e6:.4f}。含试跑的整轮估价 ¥{result["projected_total_cny"]:.4f}。'
        f'试跑门槛为失败率不超过 5%、总估价不超过 ¥6，判定为{"通过" if result["passed"] else "停止"}。\n')
    return result


runner.pilot_gate=pilot_gate
run, close = runner.run, runner.close


if __name__=='__main__':
    run()
