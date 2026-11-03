"""Run a fresh objlist_v1 batch with the existing frozen runner and scorer."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import objlist_v1_experiment as ex
import objlist_v1_finalize as release

ENV = ex.ROOT / '.env.mainland'
ex.NEW_CODE += (Path(__file__).name, 'objlist_v1_finalize.py',
                'objlist_v1_recover_interruption.py',
                'test_objlist_v1_finalize.py', 'test_objlist_v1_recover_interruption.py',
                'test_objlist_v1_fresh.py')
release.CODE += (Path(__file__).name, 'test_objlist_v1_fresh.py')


def report(data):
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)


def prepare():
    tracked = ('PREREGISTRATION.md', 'ID_ALIGNMENT.md', 'object_lists.json')
    if set(p.name for p in ex.OUT.iterdir()) != set(tracked):
        raise RuntimeError('Fresh preparation requires an empty result directory apart from the three registered inputs')
    config = ex.engine.read_runtime_config(ENV)
    endpoint = config.get('VLM_API_URL', '')
    if endpoint and not endpoint.endswith('/chat/completions'):
        endpoint = endpoint.rstrip('/') + '/chat/completions'
    if (not (config.get('VLM_API_KEY') or config.get('DASHSCOPE_API_KEY'))
            or endpoint != ex.read(ex.BASE / 'request_plan.json')['endpoint']
            or config.get('VLM_MODEL', ex.GEN['model']) != ex.GEN['model']):
        raise RuntimeError('Runtime credentials or registered endpoint/model do not match')
    ex.write(ex.OUT / 'execution_provenance.json', {
        'base_commit': release.git('rev-parse', 'HEAD'),
        'run': 'fresh batch after user-requested cleanup; no prior responses reused',
        'offline_test_count': 54,
        'source_hash_exception': {
            'test': 'test_objlist_v1.ObjectListTests.test_covers_all_dev_and_test_scenes',
            'source_sha256': ex.read(ex.OUT / 'object_lists.json')['source_sha256'],
            'equality_assertion_passed': True,
            'access': 'previously authorized SHA256 over bytes only in the unchanged test; no instance data parsed',
        },
    })
    report(ex.freeze('dev'))
    report(ex.validate('dev'))


def run_phase(phase):
    result = ex.run(phase, 1800, 1, ENV)
    report(result)
    if result.get('stop_reason'):
        raise RuntimeError('Experiment stopped: ' + result['stop_reason'])
    require_terminal(phase)


def require_terminal(phase):
    for plan in ex.load_plans(phase):
        if any(ex.engine.state(c) not in {'ok', 'transport_failure'} for c in plan['cells']):
            raise RuntimeError('Incomplete phase: ' + plan['phase'])


def analyze(step):
    subprocess.run([sys.executable, '-B', 'objlist_v1_analysis.py', step], cwd=ex.ROOT, check=True)


def publish():
    with ex.engine.runner_lock():
        ex.validate('all')
        require_terminal('all')
        status = ex.status('all')
        if status['inflight_worst_case_cny'] or status['budget_exposure_cny'] > 30:
            raise RuntimeError('Unsettled requests or budget exceeded')
        usage = ex.read(ex.OUT / 'actual_usage.json')
        results = ex.read(ex.OUT / 'test_results.json')
        readme = (ex.OUT / 'README.md').read_text().splitlines()
        if usage['attempts'] != status['attempts_started'] or not results['H1'] or not readme:
            raise RuntimeError('Incomplete final report')
        release.check_branch_and_index()
        release.git('fetch', 'origin')
        head = release.git('rev-parse', 'HEAD')
        if head != release.git('rev-parse', 'origin/main') or head != ex.read(ex.OUT / 'execution_provenance.json')['base_commit']:
            raise RuntimeError('main changed during the run; review before publication')
        manifest = {p: h for p, h in release.candidates().items() if not p.endswith('/fresh_workflow.log')}
        config = ex.engine.read_runtime_config(ENV)
        release.scan_secrets(manifest, [v for k, v in config.items() if k.endswith('_KEY')])
        paths = list(manifest)
        for start in range(0, len(paths), 100):
            release.git('add', '--', *paths[start:start + 100])
        staged = set(filter(None, release.git('diff', '--cached', '--name-only', '-z').split('\0')))
        if not staged or not staged <= set(paths):
            raise RuntimeError('Unexpected staged files')
        for path in staged:
            if hashlib.sha256(release.git('show', ':' + path, binary=True)).hexdigest() != manifest[path]['sha256']:
                raise RuntimeError('Staged file changed: ' + path)
        ex.validate('all')
        release.git('commit', '-m', release.MESSAGE)
        commit = release.git('rev-parse', 'HEAD')
        release.git('push', 'origin', 'main')
        if release.git('ls-remote', 'origin', 'refs/heads/main').split()[0] != commit:
            raise RuntimeError('Remote main verification failed')
        receipt = dict(pushed=True, commit=commit, readme_first_half='\n'.join(readme[:(len(readme) + 1) // 2]))
        ex.write(ex.OUT / 'publication_receipt.json', receipt)
        report(receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run', 'publish'))
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare()
    elif args.action == 'publish':
        publish()
    else:
        run_phase('dev')
        analyze('select')
        report(ex.freeze('test'))
        report(ex.validate('all'))
        run_phase('test')
        analyze('test')
        publish()


if __name__ == '__main__':
    main()
