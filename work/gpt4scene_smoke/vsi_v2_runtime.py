"""Isolated v1 runner instance, changed output paths and v2 budget/pilot thresholds only."""
import argparse
import importlib.util
import json
import subprocess

import vsi_v2_inputs as inputs
import vsi_v1_scoring as scoring

ROOT,OUT,LOCAL=inputs.ROOT,inputs.OUT,inputs.LOCAL
PRIVATE=LOCAL/'runtime'
spec=importlib.util.spec_from_file_location('_vsi_v2_v1_runtime',ROOT/'vsi_v1_runtime.py')
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
base.ROOT,base.OUT,base.LOCAL,base.PRIVATE=ROOT,OUT,LOCAL,PRIVATE
base.inputs=inputs
engine=base.engine
engine.OUT=PRIVATE;engine.BUDGET_MICROCNY=25_000_000
read,sha=inputs.read,inputs.sha


def write(path,value,replace=False):
    if isinstance(value,dict) and 'budget_cny' in value:value=dict(value,budget_cny=25)
    base.raw_write(path,value,replace=replace)


base.write=write;engine.write=write
config=base.config
FrozenGuard=base.FrozenGuard


def require_preregistered():
    if subprocess.check_output(['git','branch','--show-current'],cwd=ROOT).strip()!=b'main':raise ValueError('Run requires main')
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256'):
        path=OUT/name
        for revision in ('HEAD','origin/main'):
            committed=subprocess.check_output(['git','show',f'{revision}:./results/vsi_v2/{name}'],cwd=ROOT)
            if path.read_bytes()!=committed:raise ValueError('V2 preregistration not committed/pushed or changed')
    if sha(OUT/'PREREGISTRATION.md')!=(OUT/'PREREGISTRATION.sha256').read_text().split()[0]:raise ValueError('Preregistration SHA changed')


base.require_preregistered=require_preregistered


class Client(base.Client):
    def budget_snapshot(self):
        return dict(super().budget_snapshot(),budget_cny=25)


base.Client=Client
stage_counts=base.stage_counts
public_export=base.public_export


def run(stage,max_questions=50):
    result=base.run(stage,max_questions)
    if result.get('stop_reason'):
        stamp=engine.now().replace(':','').replace('.','_')
        note=f'# vsi_v2 暂停\n\n原因：{result["stop_reason"]}；新请求已停止，已发出的记录全部保留。\n\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n'
        with (OUT/f'PAUSE_NOTE_{stamp}.md').open('x') as stream:stream.write(note)
        (OUT/'PAUSE_NOTE.md').write_text(note)
    return result


def pilot_gate():
    plan=inputs.load_plan('pilot',verify_images=False)
    if len(plan['cells'])!=50:raise ValueError('Expected 10 x 5 pilot cells')
    if any(engine.state(c) not in ('ok','transport_failure') for c in plan['cells']):raise ValueError('Pilot not terminal')
    questions={r['id']:r for r in read(LOCAL/'questions.json')['pilot']}
    grouped={c:[] for c in inputs.CONDITIONS};projected={c:[] for c in inputs.CONDITIONS};invalid=[]
    for cell in plan['cells']:
        row=read(PRIVATE/'responses'/f'{cell["cell_id"]}.json')
        parsed=scoring.parsed_answer(row.get('answer') or '',cell['question_type'],questions[cell['qid']]['options'])
        if row['status']!='ok' or parsed is None:invalid.append(dict(cell_id=cell['cell_id'],status=row['status'],reason='transport_or_parse_failure'))
        if row.get('usage'):grouped[cell['config']].append(row)
        known=engine.known_usage_microcny(row.get('usage'))
        projected[cell['config']].append(known if known is not None else cell['reserved_cost_microcny'])
    ntest=len(read(OUT/'selection.json')['splits']['test'])
    cost=sum(ntest*sum(values)/len(values)/1e6 for values in projected.values())
    ledger=read(PRIVATE/'budget_ledger.json')
    estimated=cost+ledger['known_settled_cny']+ledger['completed_uncertain_reserve_cny']
    result=dict(passed=len(invalid)/50<=0.05 and estimated<=22,invalid=len(invalid),total=50,invalid_rate=len(invalid)/50,
        invalid_cells=invalid,projected_test_cny=cost,projected_total_cny=estimated,threshold_cny=22,budget_cny=25,
        conditions={c:dict(n=len(rows),mean_prompt_tokens=sum(r['usage']['prompt_tokens'] for r in rows)/len(rows) if rows else None,
            mean_completion_tokens=sum(r['usage']['completion_tokens'] for r in rows)/len(rows) if rows else None) for c,rows in grouped.items()})
    inputs.save(OUT/'pilot_gate.json',result)
    lines=['# vsi_v2 试跑','',f'50格中解析/链路失败{len(invalid)}格（{len(invalid)/50:.1%}）；门槛为最多5%。',
        f'正式测试估价¥{cost:.4f}；加试跑已知用量与未知预留，预计总占用¥{estimated:.4f}，门槛¥22。',
        f'试跑门槛：{"通过" if result["passed"] else "未通过，停止正式调用"}。','',
        '| 条件 | 有用量格数 | 平均输入token | 平均输出token |','|---|---:|---:|---:|']
    for c,row in result['conditions'].items():lines.append(f'| {c} | {row["n"]} | {row["mean_prompt_tokens"]} | {row["mean_completion_tokens"]} |')
    for row in invalid:lines.append(f'- {row["cell_id"]}: {row["status"]}')
    with (OUT/'PILOT.md').open('x') as stream:stream.write('\n'.join(lines)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('pilot','test','gate'));parser.add_argument('--max-questions',type=int,default=50)
    args=parser.parse_args()
    if args.stage=='gate':raise SystemExit(0 if pilot_gate()['passed'] else 3)
    result=run(args.stage,args.max_questions)
    raise SystemExit(2 if result.get('stop_reason') else 0)
