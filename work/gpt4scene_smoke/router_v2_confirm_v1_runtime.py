"""Checkpointed two-model dispatch with a joint six-yuan budget and a ten-cell pilot."""
import argparse
from collections import Counter
import importlib.util
import signal
from statistics import mean

import router_v2_confirm_v1_inputs as i
import vsi_v1_scoring as official

spec=importlib.util.spec_from_file_location('_router_v2_transport',i.ROOT/'vsi_metric_confirm_v2_runtime.py')
transport=importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
base,engine=transport.base,transport.engine
PRIVATE=i.LOCAL/'runtime'
for module in (transport,base):
    module.inputs,module.OUT,module.LOCAL,module.PRIVATE=i,i.OUT,i.LOCAL,PRIVATE
engine.OUT,engine.BUDGET_MICROCNY=PRIVATE,i.BUDGET*1_000_000


def published():
    i.registration()
    if (i.OUT/'RUN_CLOSED.json').exists():
        raise ValueError('Request ledger closed')
    for name in ('freeze.sha256','freeze.json'):
        i.git_file_matches(i.OUT/name,'HEAD')


class Client(transport.Client):
    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self),budget_cny=i.BUDGET,prices=i.PRICES,
                    scope='router_v2_confirm_v1 development pilot plus new holdout-2 relative-distance R_U32')


base.Client=Client
base.require_preregistered=published


def assess(samples, questions, n_by_model, exposure):
    invalid=[]; truncated=[]; groups={m:[] for m in i.MODELS}
    for c,r in samples:
        q=questions[c['qid']]
        valid=(r['status']=='ok' and official.parsed_answer(r.get('answer') or '',i.REL,q['options']) is not None)
        if not valid: invalid.append(c['cell_id'])
        if r.get('finish_reason')=='length': truncated.append(c['cell_id'])
        known=transport.known_cost(c['config'],r.get('usage'))
        groups[c['model_key']].append((known if known is not None else c['reserved_cost_microcny'],r.get('usage')))
    i.require(all(len(v)==5 for v in groups.values()) and len(questions)==5,'Incomplete pilot cohort')
    stats={}
    for model,rows in groups.items():
        use=[x[1] for x in rows if x[1] and transport.known_cost(model,x[1]) is not None]
        stats[model]=dict(n=5,usage_n=len(use),average_input=mean(u['prompt_tokens'] for u in use) if use else None,
                          average_output=mean(u['completion_tokens'] for u in use) if use else None,
                          projected_formal_cny=mean(c for c,_ in rows)*n_by_model[model]/1e6)
    estimate=exposure+sum(r['projected_formal_cny'] for r in stats.values())
    return dict(passed=len(invalid)/10<=.05 and estimate<=5,invalid=invalid,truncated=truncated,
                failure_rate=len(invalid)/10,models=stats,pilot_exposure_cny=exposure,projected_total_cny=estimate,
                threshold_cny=5,hard_cap_cny=i.BUDGET)


def pilot_gate():
    if (i.OUT/'pilot_gate.json').exists() and (i.OUT/'PILOT.md').exists():
        return i.read(i.OUT/'pilot_gate.json')
    plan=i.load_plan('pilot',False)
    i.require(all(engine.state(c) in ('ok','transport_failure') for c in plan['cells']),'Pilot not terminal')
    samples=[(c,i.read(PRIVATE/'responses'/(c['cell_id']+'.json'))) for c in plan['cells']]
    qs={q['id']:q for q in i.read(i.LOCAL/'questions.json')['pilot']}
    ledger=i.read(PRIVATE/'budget_ledger.json')
    formal=Counter(c['model_key'] for c in i.load_plan('test',False)['cells'])
    result=assess(samples,qs,formal,ledger['budget_exposure_cny'])
    result.update(known_cny=ledger['known_settled_cny'],unknown_cny=ledger['uncertain_reserve_cny'],
                  attempts=ledger['attempts_started'])
    i.save(i.OUT/'pilot_gate.json',result)
    rows=['# 开发集试跑','',f"5 题 × 2 模型，共 10 格。无法解析或链路失败 {len(result['invalid'])}/10，"
          f"截断 {len(result['truncated'])} 格。试跑已知 ¥{result['known_cny']:.6f}，未知预留 ¥{result['unknown_cny']:.6f}。",'',
          '| 模型 | 可用 usage | 平均输入 token | 平均输出 token | 58 格正式费用估计（元） |','|---|---:|---:|---:|---:|']
    for m,r in result['models'].items():
        rows.append(f"| {m} | {r['usage_n']}/5 | {r['average_input']} | {r['average_output']} | {r['projected_formal_cny']:.6f} |")
    rows+=['',f"整轮估计 ¥{result['projected_total_cny']:.6f}；预算门槛 ¥5，解析失败率门槛 5%。"
           f"决定为{'继续' if result['passed'] else '停止'}。",'']
    i.text(i.OUT/'PILOT.md','\n'.join(rows))
    return result


def closure():
    verify_record={}
    all_cells=[c for stage in ('pilot','test') for c in i.load_plan(stage,False)['cells']]
    starts={p.name for p in (PRIVATE/'attempt_starts').glob('*.json')}
    attempts={p.name for p in (PRIVATE/'attempts').glob('*.json')}
    paths=list((PRIVATE/'responses').glob('*.json'))
    i.require(starts==attempts and len(paths)==len(all_cells) and
              {p.stem for p in paths}=={c['cell_id'] for c in all_cells},'Unsettled/missing records')
    states=Counter(engine.state(c) for c in all_cells)
    i.require(set(states)<={'ok','transport_failure'},'Unknown terminal state')
    ledger=i.read(PRIVATE/'budget_ledger.json')
    i.require(ledger['inflight_attempts']==0 and ledger['budget_exposure_cny']<=i.BUDGET and
              ledger['attempts_started']==len(attempts),'Ledger not settled')
    for folder in ('attempt_starts','attempts','responses'):
        verify_record.update({str(p):i.sha(p) for p in sorted((PRIVATE/folder).glob('*.json'))})
    i.save(i.OUT/'RUN_CLOSED.json',dict(status=states,attempts=len(attempts),known_cny=ledger['known_settled_cny'],
           unknown_cny=ledger['uncertain_reserve_cny'],record_hashes=verify_record))


def run(stage):
    if (i.OUT/'RUN_CLOSED.json').exists():
        return
    if stage=='test' and not pilot_gate()['passed']:
        raise SystemExit('Pilot gate stopped formal requests')
    while True:
        result=base.run(stage,max_questions=20)
        if result.get('stop_reason'):
            stamp=engine.now().replace(':','').replace('.','_')
            i.save(i.OUT/f'STOP_{stamp}.json',result)
            raise SystemExit('Stopped: '+result['stop_reason'])
        if result['complete']:
            break
    if stage=='pilot':
        gate=pilot_gate()
        print('Pilot gate:',gate['passed'],'invalid:',len(gate['invalid']),'projected CNY:',gate['projected_total_cny'],flush=True)
        if not gate['passed']: raise SystemExit(3)
    else:
        closure()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=('pilot','test'))
    stage=p.parse_args().stage
    signal.signal(signal.SIGTERM,transport.stop_handler)
    signal.signal(signal.SIGINT,transport.stop_handler)
    run(stage)
