"""Run the sparse-marker pilot, tests and registered offline analysis."""
from datetime import datetime
from collections import Counter
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

import gpt4o_v1_workflow as publication
import sparse_v1_inputs as inputs
import sparse_v1_runtime as runtime

ROOT, OUT = runtime.ROOT, runtime.OUT
publication.OUT = OUT


def tests():
    names = sorted(p.name for p in ROOT.glob('test_sparse_v1*.py'))
    subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *names],
                   cwd=ROOT, check=True)


def publish(message, sources=False):
    paths = list(publication.result_files())
    if sources:
        paths += list(ROOT.glob('sparse_v1_*.py')) + list(ROOT.glob('test_sparse_v1*.py'))
    # Both providers use the same ignored dotenv, with their own runtime adapters.
    secrets = [runtime.api_configuration(model)[1].encode() for model in runtime.MODEL_CONFIG]
    for path in paths:
        content = path.read_bytes()
        if any(secret in content for secret in secrets):
            raise RuntimeError('Provider credential found in publication content')
    publication.publish(paths, message)


def run_stage(model, stage):
    plan = inputs.plan_path(model, stage)
    inputs.prepare(model, stage)
    stamp = datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S')
    log = OUT / f'{model}_{stage}_{stamp}.log'
    with log.open('xb') as stream:
        result = subprocess.run([sys.executable, '-u', '-B', 'sparse_v1_runtime.py', model, stage,
                                 '--plan', str(plan)], cwd=ROOT, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT)
    print(f'{model} {stage} exited {result.returncode}; {log.name}', flush=True)
    return result.returncode


def main():
    runtime.require_preregistration()
    tests()
    # Freeze the exact files to be used by each stage before the first call.
    for model in runtime.MODEL_CONFIG:
        for stage in ('pilot', 'test'):
            inputs.prepare(model, stage)
    publish('Freeze sparse marker input plans and implementation', sources=True)
    for model in runtime.MODEL_CONFIG:
        if run_stage(model, 'pilot'):
            publish(f'Preserve sparse {model} pilot failure')
            return 4
    gate_path = OUT / 'pilot_gate.json'
    gate = runtime.read(gate_path) if gate_path.exists() else runtime.pilot_gate()
    lines = ['# sparse_v1 开发集试跑', '',
             f"GPT-4o 正式1000格外推费用为 ${gate['estimated_openai_test_usd']:.4f}。", '',
             '| 模型 | 条件 | 成功格数 | 平均输入 token | 500题估价 |', '|---|---|---:|---:|---:|']
    for model, stats in gate['conditions'].items():
        for condition, value in stats.items():
            lines.append(f"| {model} | {condition} | {value['successful']} | {value['mean_prompt_tokens']:.1f} | {value['estimated_500_cost']:.5f} |")
    lines.extend(['', '以下为试跑实际返回的模型与指纹：'])
    for model in runtime.MODEL_CONFIG:
        responses = [runtime.read(p) for p in (OUT / 'runtime' / model / 'responses').glob('*.json')]
        responses = [r for r in responses if r['stage'] == 'pilot']
        models = dict(Counter(r.get('model') for r in responses))
        fingerprints = dict(Counter(str(r.get('system_fingerprint')) for r in responses))
        lines.append(f'- {model}：model={models}；system_fingerprint={fingerprints}。')
    lines.extend(['', '费用门槛通过。' if gate['eligible_for_test'] else '费用门槛未通过，暂停正式测试。'])
    pilot = OUT / 'PILOT.md'
    content = '\n'.join(lines)+'\n'
    if pilot.exists():
        if pilot.read_text(encoding='utf-8') != content:
            raise RuntimeError('Existing pilot report differs; retain it and inspect before resuming')
    else:
        with pilot.open('x', encoding='utf-8') as stream:
            stream.write(content)
    publish('Record sparse marker development pilot and budget gate')
    if not gate['eligible_for_test']:
        return 3
    import sparse_v1_analysis as analysis
    scoring_manifest = OUT / 'scoring_manifest.json'
    if scoring_manifest.exists():
        frozen = runtime.sha(scoring_manifest)
        analysis.verify_frozen(scoring_manifest, frozen)
    else:
        frozen = analysis.freeze(inputs.plan_path('gpt4o','test'), inputs.plan_path('qwen','test'), OUT/'render_manifest.json')
    for model in runtime.MODEL_CONFIG:
        code = run_stage(model, 'test')
        publish(f'Record sparse marker {model} test stage (exit {code})')
        if code:
            return code
    analysis.score(analysis.OUT / 'scoring_manifest.json', frozen)
    tests()
    publish('Score preregistered sparse marker replication')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
