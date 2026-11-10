"""Two-model metric confirmation adapter; unchanged audited retry/accounting engine."""
import argparse
import importlib.util
import signal
import subprocess

import vsi_metric_confirm_v1_inputs as inputs
import vsi_v1_scoring as scoring
from vsi_v2_runtime import config

ROOT,OUT,LOCAL=inputs.ROOT,inputs.OUT,inputs.LOCAL
PRIVATE=LOCAL/'runtime'
spec=importlib.util.spec_from_file_location('_confirm_vsi_original_runtime',ROOT/'vsi_v1_runtime.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.ROOT,base.OUT,base.LOCAL,base.PRIVATE=ROOT,OUT,LOCAL,PRIVATE
base.inputs=inputs; base.config=config
engine=base.engine
engine.OUT=PRIVATE; engine.BUDGET_MICROCNY=20_000_000; engine.INPUT_UPPER=32000
read,sha=inputs.read,inputs.sha
active_client=None


def known_cost(name,usage):
    if not isinstance(usage,dict):return None
    a,b=usage.get('prompt_tokens'),usage.get('completion_tokens')
    if any(not isinstance(x,int) or isinstance(x,bool) or x<0 for x in (a,b)):return None
    pi,po=inputs.PRICES[name.split('_')[0]]
    return a*pi+b*po


def settlement(record,reserve):
    cost=known_cost(record['config'],record.get('usage'))
    if cost is None:return 0,reserve
    return (cost,0) if record['status']=='ok' else (cost,max(0,reserve-cost))


def write(path,value,replace=False):
    if isinstance(value,dict) and 'budget_cny' in value:value=dict(value,budget_cny=inputs.BUDGET)
    base.raw_write(path,value,replace=replace)


engine.settlement=settlement
base.write=engine.write=write


def require_preregistered():
    if (OUT/'RUN_CLOSED.json').exists():raise ValueError('Run closed; further requests prohibited')
    if subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).strip()!=b'main':raise ValueError('Requires main')
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256'):
        for rev in ('HEAD','origin/main'):
            body=subprocess.check_output(['git','show',f'{rev}:./results/vsi_metric_confirm_v1/{name}'],cwd=ROOT)
            if body!=(OUT/name).read_bytes():raise ValueError('Preregistration not committed/pushed or changed')
    if sha(OUT/'PREREGISTRATION.md')!=(OUT/'PREREGISTRATION.sha256').read_text().split()[0]:raise ValueError('Preregistration changed')


base.require_preregistered=require_preregistered


class Client(base.Client):
    def __init__(self,*args):
        super().__init__(*args)
        global active_client
        active_client=self

    def budget_snapshot(self):
        return dict(engine.Client.budget_snapshot(self),budget_cny=inputs.BUDGET,prices=inputs.PRICES,
                    scope='Only new vsi_metric_confirm_v1 pilot/formal attempts; prior runs excluded')

    def settle(self,cell,number,record):
        try:
            if record['status']=='ok':
                if (record.get('response_json') or {}).get('model')!=cell['generation']['model']:self.halt('unexpected_model')
                if known_cost(cell['config'],record.get('usage')) is None:self.halt('missing_usage')
                if record.get('reasoning_content'):self.halt('unexpected_thinking_content')
            if record.get('http_status') in (401,403):self.halt('api_access_denied')
            with self.slots:
                if record.get('http_status')==429 and self.limit==4:
                    self.limit=2
                    write(PRIVATE/'rate_limit.json',dict(workers=2,at=engine.now(),cell_id=cell['cell_id']))
                    print('HTTP429: concurrency reduced to 2',flush=True)
            engine.Client.settle(self,cell,number,record)
            cost=known_cost(cell['config'],record.get('usage'))
            if cost is not None and cost>cell['reserved_cost_microcny']:self.halt('usage_exceeds_reservation')
        finally:self.release()


base.Client=Client
stage_counts,public_export=base.stage_counts,base.public_export


def terminal(plan):return all(engine.state(c) in ('ok','transport_failure') for c in plan['cells'])


def run(stage,max_questions=50):
    if stage not in ('pilot','baseline','hint'):raise ValueError('Invalid dispatch phase')
    if stage!='pilot' and not read(OUT/'pilot_gate.json')['passed']:raise ValueError('Pilot gate failed')
    if stage=='hint' and not terminal(inputs.load_plan('baseline',False)):raise ValueError('Baselines must finish first')
    return base.run(stage,max_questions)


def assess_gate(cells,rows,questions,formal_cells,exposure):
    invalid=[]; truncated=[]; groups={m:[] for m in inputs.MODELS}
    for c,r in zip(cells,rows,strict=True):
        valid=scoring.parsed_answer(r.get('answer') or '',c['question_type'],questions[c['qid']]['options']) is not None
        if r['status']!='ok' or not valid:invalid.append(dict(cell_id=c['cell_id'],status=r['status'],parse_valid=valid))
        if r.get('finish_reason')!='stop':truncated.append(dict(cell_id=c['cell_id'],finish_reason=r.get('finish_reason')))
        if known_cost(c['config'],r.get('usage')) is not None:groups[c['model_key']].append(r)
    stats={}
    for m,group in groups.items():
        n=len(group); count=sum(c['model_key']==m for c in formal_cells)
        stats[m]=dict(n_usage=n,formal_requests=count,
            mean_prompt_tokens=sum(r['usage']['prompt_tokens'] for r in group)/n if n else None,
            mean_completion_tokens=sum(r['usage']['completion_tokens'] for r in group)/n if n else None,
            projected_formal_cny=count*sum(known_cost(m,r['usage']) for r in group)/n/1e6 if n else None)
    estimate=exposure+sum(x['projected_formal_cny'] for x in stats.values()) if all(x['n_usage'] for x in stats.values()) else None
    return dict(passed=len(invalid)/len(cells)<=.05 and estimate is not None and estimate<=18,
        invalid=len(invalid),total=len(cells),invalid_rate=len(invalid)/len(cells),invalid_cells=invalid,
        non_stop_outputs=truncated,models=stats,projected_total_cny=estimate,pilot_exposure_cny=exposure,
        threshold_cny=18,budget_cny=20,projection='Model-specific mean pilot hint usage for every baseline/hint formal request, plus pilot known cost and unknown reserve; no future retry discount')


def pilot_gate():
    plan=inputs.load_plan('pilot',False)
    if len(plan['cells'])!=20 or not terminal(plan):raise ValueError('All20 pilot cells must terminate')
    questions={q['id']:q for q in read(LOCAL/'questions.json')['pilot']}
    rows=[read(PRIVATE/'responses'/f'{c["cell_id"]}.json') for c in plan['cells']]
    result=assess_gate(plan['cells'],rows,questions,inputs.load_plan('test',False)['cells'],read(PRIVATE/'budget_ledger.json')['budget_exposure_cny'])
    result['returned_models']=sorted({(read(p).get('response_json') or {}).get('model') for p in (PRIVATE/'attempts').glob('*.json') if (read(p).get('response_json') or {}).get('model')})
    inputs.save(OUT/'pilot_gate.json',result)
    lines=['# vsi_metric_confirm_v1 试跑','',f'20次终结请求，解析/链路失败 {result["invalid"]}/20；非stop输出 {len(result["non_stop_outputs"])}。门槛：解析/链路失败≤5%，整轮估价≤¥18。',
        f'含试跑预算占用的预计整轮费用：¥{result["projected_total_cny"]}；试跑占用¥{result["pilot_exposure_cny"]:.6f}；硬上限¥20。通过：{result["passed"]}。','',
        '| 模型 | 有usage格数 | 平均输入token | 平均输出token | 正式格数 | 正式估价元 |','|---|---:|---:|---:|---:|---:|']
    for m,s in result['models'].items():lines.append(f'| {m} | {s["n_usage"]} | {s["mean_prompt_tokens"]} | {s["mean_completion_tokens"]} | {s["formal_requests"]} | {s["projected_formal_cny"]} |')
    lines+=['','返回模型：'+', '.join(result['returned_models']),
            '估计用试跑含提示32帧请求的模型分别均值，应用于全部正式请求；保守包含提示文本，不以未来重试免费为前提。后续重试逐次预留。只检查格式，未读取参考答案或计算正确率。',
            '截断单列，不更改max_tokens或重试有效HTTP200。既有官方首token解析与评分保持不变。']
    lines += ['- '+str(x) for x in result['invalid_cells']+result['non_stop_outputs']]
    inputs.text(OUT/'PILOT.md','\n'.join(lines)+'\n')
    return result


def stop_handler(signum,frame):
    if active_client is not None:
        active_client.halt('signal_'+str(signum));print('Stop dispatch; draining active requests.',flush=True)
    else:raise SystemExit(128+signum)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,stop_handler);signal.signal(signal.SIGINT,stop_handler)
    p=argparse.ArgumentParser();p.add_argument('stage',choices=('pilot','baseline','hint','gate'));p.add_argument('--max-questions',type=int,default=50);a=p.parse_args()
    if a.stage=='gate':raise SystemExit(0 if pilot_gate()['passed'] else 3)
    result=run(a.stage,a.max_questions);raise SystemExit(2 if result.get('stop_reason') else 0)
