"""Same request, retry, concurrency and checkpoint engine; selected model and prices."""
import argparse
import importlib.util
import json
import subprocess

import vsi_v3_inputs as inputs
import vsi_v3_select_available as probe
import vsi_v2_runtime as prior
import vsi_v1_scoring as scoring

ROOT,OUT,LOCAL=inputs.ROOT,inputs.OUT,inputs.LOCAL
PRIVATE=LOCAL/'runtime'
spec=importlib.util.spec_from_file_location('_vsi_v3_v1_runtime',ROOT/'vsi_v1_runtime.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.ROOT,base.OUT,base.LOCAL,base.PRIVATE=ROOT,OUT,LOCAL,PRIVATE
base.inputs=inputs
engine=base.engine;engine.OUT=PRIVATE;engine.INPUT_UPPER=16_000
read,sha=inputs.read,inputs.sha
config=prior.config
base.config=config
FrozenGuard=base.FrozenGuard


def known_usage_microcny(usage):return probe.known_cost(inputs.GEN['model'],usage)


engine.known_usage_microcny=known_usage_microcny


def write(path,value,replace=False):
    if isinstance(value,dict) and 'budget_cny' in value:value=dict(value,budget_cny=30)
    base.raw_write(path,value,replace=replace)


base.write=write;engine.write=write


def require_preregistered():
    if subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).strip()!=b'main':raise ValueError('Requires main')
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256'):
        for revision in ('HEAD','origin/main'):
            content=subprocess.check_output(['git','show',f'{revision}:./results/vsi_v3/{name}'],cwd=ROOT)
            if content!=(OUT/name).read_bytes():raise ValueError('Preregistration not committed/pushed or changed')
    if sha(OUT/'PREREGISTRATION.md')!=(OUT/'PREREGISTRATION.sha256').read_text().split()[0]:raise ValueError('Preregistration changed')


base.require_preregistered=require_preregistered


class Client(base.Client):
    carry=None

    def budget_snapshot(self):
        result=super().budget_snapshot();c=self.carry
        if c is None:raise ValueError('Prior probe accounting not configured')
        return dict(result,budget_cny=30,input_cny_per_million=2,output_cny_per_million=12,
            prior_attempts=c['prior_attempts'],prior_exposure_cny=c['prior_exposure_microcny']/1e6,
            total_known_usage_cny=result['known_settled_cny']+c['prior_known_cost_microcny']/1e6,
            total_unknown_reserve_cny=result['uncertain_reserve_cny']+c['prior_unknown_microcny']/1e6,
            total_exposure_cny=result['budget_exposure_cny']+c['prior_exposure_microcny']/1e6)

    def settle(self,cell,number,record):
        if probe.reasoning_evidence(record.get('response_json') or {}):self.halt('unexpected_thinking_content')
        super().settle(cell,number,record)


base.Client=Client
stage_counts=base.stage_counts
public_export=base.public_export


def configure(plan):
    Client.carry=plan
    engine.BUDGET_MICROCNY=30_000_000-plan['prior_exposure_microcny']


def run(stage,max_questions=50):
    plan=inputs.load_plan(stage);configure(plan)
    result=base.run(stage,max_questions)
    if result.get('stop_reason'):
        stamp=engine.now().replace(':','').replace('.','_')
        with (OUT/f'PAUSE_NOTE_{stamp}.md').open('x') as f:f.write('# vsi_v3 运行停止\n\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


def pilot_gate():
    plan=inputs.load_plan('pilot',verify_images=False)
    if len(plan['cells'])!=40:raise ValueError('Expected exactly 40 pilot cells')
    if any(engine.state(c) not in ('ok','transport_failure') for c in plan['cells']):raise ValueError('Pilot not terminal')
    questions={r['id']:r for r in read(LOCAL/'questions.json')['pilot']}
    grouped={c:[] for c in inputs.CONDITIONS};costs={c:[] for c in inputs.CONDITIONS};invalid=[]
    for cell in plan['cells']:
        row=read(PRIVATE/'responses'/f'{cell["cell_id"]}.json')
        parsed=scoring.parsed_answer(row.get('answer') or '',cell['question_type'],questions[cell['qid']]['options'])
        if row['status']!='ok' or parsed is None or row.get('finish_reason')!='stop':
            invalid.append(dict(cell_id=cell['cell_id'],status=row['status'],parse_valid=parsed is not None,finish_reason=row.get('finish_reason')))
        if row.get('usage'):grouped[cell['config']].append(row)
        cost=known_usage_microcny(row.get('usage'));costs[cell['config']].append(cost if cost is not None else cell['reserved_cost_microcny'])
    projected=sum(570*sum(v)/len(v)/1e6 for v in costs.values())
    ledger=read(PRIVATE/'budget_ledger.json')
    estimate=projected+ledger['total_exposure_cny']
    attempts=[read(p) for p in (PRIVATE/'attempts').glob('*.json')]
    models=sorted({a['response_json']['model'] for a in attempts if isinstance(a.get('response_json'),dict) and a['response_json'].get('model')})
    result=dict(passed=len(invalid)/40<=.05 and estimate<=27,invalid=len(invalid),total=40,invalid_rate=len(invalid)/40,
        invalid_cells=invalid,projected_test_cny=projected,projected_total_cny=estimate,threshold_cny=27,budget_cny=30,
        prior_and_pilot_exposure_cny=ledger['total_exposure_cny'],returned_models=models,
        conditions={c:dict(n=len(rows),mean_prompt_tokens=sum(r['usage']['prompt_tokens'] for r in rows)/len(rows) if rows else None,
            mean_completion_tokens=sum(r['usage']['completion_tokens'] for r in rows)/len(rows) if rows else None) for c,rows in grouped.items()})
    inputs.save(OUT/'pilot_gate.json',result)
    lines=['# vsi_v3 试跑','',f'模型：{inputs.GEN["model"]}。40格中解析/链路失败{len(invalid)}格，门槛为不超过5%。',
        f'正式2280格估计¥{projected:.6f}；加此前试探、40格试跑已知费用与未知预留，估计整轮预算占用¥{estimate:.6f}。门槛¥27，总上限¥30。',
        f'试跑门槛：{"通过" if result["passed"] else "未通过，停止正式调用"}。','',
        '| 条件 | 有用量格数 | 平均输入token | 平均输出token |','|---|---:|---:|---:|']
    for c,row in result['conditions'].items():lines.append(f'| {c} | {row["n"]} | {row["mean_prompt_tokens"]} | {row["mean_completion_tokens"]} |')
    lines += ['', '返回model：'+', '.join(models)+'。',
              '费用使用北京标准价：输入¥2/百万tokens、输出¥12/百万tokens；未假定缓存折扣或免费额度。此前6次无usage错误保留¥6预留，未知预留不等于实际收费。']
    for row in invalid:lines.append('- '+json.dumps(row,ensure_ascii=False))
    with (OUT/'PILOT.md').open('x') as f:f.write('\n'.join(lines)+'\n')
    if not result['passed']:
        with (OUT/'PAUSE_NOTE_PILOT.md').open('x') as f:f.write('# vsi_v3 试跑门槛停止\n\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n\n未启动正式测试，所有尝试和预留均保留。\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('stage',choices=('pilot','test','gate'));p.add_argument('--max-questions',type=int,default=50);a=p.parse_args()
    if a.stage=='gate':raise SystemExit(0 if pilot_gate()['passed'] else 3)
    result=run(a.stage,a.max_questions);raise SystemExit(2 if result.get('stop_reason') else 0)
