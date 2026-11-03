#!/usr/bin/env python3
"""Offline completion/publication guard; default check never mutates Git.

The frozen inference and scoring programs remain unchanged. Freeze this helper
before use. Publication is an explicit --publish action after all registered
results exist; no model request or reference-answer access occurs here.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import objlist_v1_experiment as ex
import objlist_v1_recover_interruption as recovery

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
OUT = ROOT / 'results/objlist_v1'
DIR = OUT / 'finalization_20261103'
CODE = ('objlist_v1_experiment.py', 'test_objlist_v1_experiment.py',
        'objlist_v1_analysis.py', 'test_objlist_v1_analysis.py',
        'objlist_v1_recover_interruption.py', 'test_objlist_v1_recover_interruption.py',
        'objlist_v1_finalize.py', 'test_objlist_v1_finalize.py')
SELF_CODE = CODE[-2:]
REMOTE = 'https://github.com/princeJimmy/stat3799-spatial-reasoning.git'
MAX_BYTES = 95 * 1024 * 1024
MESSAGE = 'Run objlist_v1 object-list experiment and scoring'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save_new(path, value):
    data = json.dumps(value, ensure_ascii=False, indent=2) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text() != data:
            raise RuntimeError('Existing publication artifact differs: ' + path.name)
    else:
        with path.open('x', encoding='utf-8') as stream:
            stream.write(data)


def git(*args, binary=False):
    done = subprocess.run(['git', *args], cwd=REPO, capture_output=True, check=False)
    if done.returncode:
        # Never echo subprocess diagnostics: credential helpers may include URLs.
        raise RuntimeError('Git operation failed: ' + args[0])
    return done.stdout if binary else done.stdout.decode().strip()


def freeze():
    value = dict(schema='objlist-finalization-v1', code_sha256={name: sha(ROOT / name) for name in SELF_CODE},
                 scope='Validate completed results; stage only registered new code and objlist results; normal main push')
    save_new(DIR / 'frozen_code.json', value)
    save_new(DIR / 'frozen_code.sha256.json', dict(sha256=sha(DIR / 'frozen_code.json')))
    return dict(frozen=True, sha256=sha(DIR / 'frozen_code.json'), api_called=False)


def verify_self():
    path = DIR / 'frozen_code.json'
    if not path.exists() or sha(path) != read(DIR / 'frozen_code.sha256.json')['sha256']:
        raise RuntimeError('Finalization manifest absent or changed')
    hashes = read(path)['code_sha256']
    if set(hashes) != set(SELF_CODE) or any(sha(ROOT / name) != digest for name, digest in hashes.items()):
        raise RuntimeError('Finalization source changed')


def active_workflow():
    path = OUT / 'resume_execution_20261103.json'
    if not path.exists():
        return False
    try:
        os.kill(read(path)['workflow_pid'], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        raise RuntimeError('Cannot prove the experiment workflow has exited')
    return True


def completion():
    required = ('test_request_plan.json', 'dev_selection.json', 'dev_results.json',
                'dev_log.md', 'test_results.json', 'actual_usage.json', 'README.md')
    missing = [name for name in required if not (OUT / name).is_file()]
    if missing:
        raise RuntimeError('Experiment not ready; missing: ' + ', '.join(missing))
    if active_workflow():
        raise RuntimeError('Experiment workflow is still active')
    ex.validate('all')
    recovery.verify()
    verify_interruption()
    plans = ex.load_plans('all')
    selected = read(OUT / 'dev_selection.json')['selected']
    if selected not in ('L1', 'L2', 'L3', 'L4'):
        raise RuntimeError('Invalid selected condition')
    expected = {'dev': 800, 'test': 500 if selected == 'L3' else 1000}
    if {p['phase']: len(p['cells']) for p in plans} != expected:
        raise RuntimeError('Registered phase sizes differ')
    cells = {c['cell_id']: c for p in plans for c in p['cells']}
    responses = {p.stem: read(p) for p in (OUT / 'responses').glob('*.json')}
    if set(responses) != set(cells) or any(r.get('cell_id') != name for name, r in responses.items()):
        raise RuntimeError('Response directory differs from the registered cell set')
    if any(ex.engine.state(c) not in ('ok', 'transport_failure') for c in cells.values()):
        raise RuntimeError('Unfinished or unknown cell remains')
    starts = {p.name: read(p) for p in (OUT / 'attempt_starts').glob('*.json')}
    attempts = {p.name: read(p) for p in (OUT / 'attempts').glob('*.json')}
    if set(starts) != set(attempts):
        raise RuntimeError('Unresolved attempt starts remain')
    for name, start in starts.items():
        cell = cells.get(start.get('cell_id'))
        done = attempts[name]
        if (cell is None or start.get('cell_sha256') != cell['cell_sha256']
                or done.get('cell_sha256') != cell['cell_sha256']
                or done.get('attempt') != start.get('attempt')
                or done.get('status') not in ('ok', 'transport_failure')):
            raise RuntimeError('Attempt provenance mismatch')
    status = ex.status('all')
    if status['budget_exposure_cny'] > 30 or status['inflight_worst_case_cny'] != 0:
        raise RuntimeError('Budget exceeded or unsettled reservation remains')
    usage = read(OUT / 'actual_usage.json')
    if (usage['attempts'] != len(attempts)
            or abs(usage['budget_exposure_cny'] - status['budget_exposure_cny']) > 0.0000001
            or abs(usage['known_nominal_cost_cny'] - status['known_settled_cny']) > 0.0000001):
        raise RuntimeError('Final usage does not match attempt accounting')
    test = read(OUT / 'test_results.json')
    dev = read(OUT / 'dev_results.json')
    if (test['selected'] != selected or test['H1']['selected'] != selected
            or dev['selection']['selected'] != selected
            or next(p for p in plans if p['phase'] == 'test')['selected'] != selected):
        raise RuntimeError('Selection differs across frozen/generated artifacts')
    primary = test['comparisons']['selected_vs_P']
    delta = primary['delta']['strict_em']
    pvalue = primary['paired_tests']['strict_em']['mcnemar_exact_two_sided_p']
    verdict = '支持' if delta > 0 and pvalue < .05 else ('方向一致、未达显著' if delta > 0 else '不支持')
    if test['H1'] != dict(test['H1'], delta=delta, exact_two_sided_p=pvalue, verdict=verdict):
        raise RuntimeError('H1 differs from the preregistered decision rule')
    text = (OUT / 'README.md').read_text()
    if f'**{selected}**' not in text or f'**H1：{verdict}**' not in text:
        raise RuntimeError('README selection/H1 differs from generated results')
    return dict(selected=selected, H1=verdict, phase_sizes=expected,
                attempts=len(attempts), known_cost_cny=usage['known_nominal_cost_cny'],
                budget_exposure_cny=usage['budget_exposure_cny'])


def verify_interruption():
    recovered = read(OUT / 'recovery_20261103/applied.json')
    interrupted = recovered['target']
    number = recovered['attempt']
    attempt_file = OUT / 'attempts' / f'{interrupted}_{number}.json'
    response_file = OUT / 'responses' / f'{interrupted}.json'
    if (sha(attempt_file) != recovered['appended_attempt_sha256']
            or sha(response_file) != recovered['appended_response_sha256']
            or any((OUT / 'attempt_starts' / f'{interrupted}_{n}.json').exists()
                   for n in range(number + 1, 5))):
        raise RuntimeError('Authorized interruption record changed or was replayed')


def excluded(relative):
    parts = relative.parts
    name = relative.name
    return (any(p in ('deps', '__pycache__', '.git', 'node_modules', 'cache', 'caches', '.cache', 'tmp', 'temp') for p in parts)
            or any(p.startswith('.env') for p in parts)
            or name.endswith(('.lock', '.tmp', '.pyc')) or '.tmp.' in name
            or name.lower() in ('lock', 'lockfile')
            or (relative.parent.name == DIR.name and name not in ('frozen_code.json', 'frozen_code.sha256.json')))


def candidates():
    files = [ROOT / name for name in CODE]
    files += [p for p in OUT.rglob('*') if p.is_file() and not excluded(p.relative_to(OUT))]
    result = {}
    for path in sorted(set(files)):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise RuntimeError('Publication candidate is missing, a symlink, or too large')
        relative = path.relative_to(REPO).as_posix()
        result[relative] = dict(sha256=sha(path), bytes=path.stat().st_size)
    return result


def verify_candidates(manifest):
    if candidates() != manifest:
        raise RuntimeError('Publication candidates changed after review')


def scan_secrets(manifest, secret_values):
    keys = [key.encode() for key in secret_values if key]
    pattern = re.compile(rb'sk-ws-[A-Za-z0-9._-]{20,}')
    for relative in manifest:
        data = (REPO / relative).read_bytes()
        if any(key in data for key in keys) or pattern.search(data):
            raise RuntimeError('Secret detected in publication candidates; no content printed')


def check_git_identity():
    if git('branch', '--show-current') != 'main':
        raise RuntimeError('Publication requires main')
    if git('remote', 'get-url', 'origin') != REMOTE:
        raise RuntimeError('Unexpected origin remote')


def check_branch_and_index():
    check_git_identity()
    if git('diff', '--cached', '--name-only', '-z'):
        raise RuntimeError('Preexisting staged files; refusing to mix changes')


def check():
    verify_self()
    completed = completion()
    check_branch_and_index()
    manifest = candidates()
    scan_secrets(manifest, ())
    review = dict(completion=completed, files=manifest, file_count=len(manifest),
                  source_manifest_sha256=sha(DIR / 'frozen_code.json'), api_called=False)
    save_new(DIR / 'publication_manifest.json', review)
    return review


def publish(env_file):
    verify_self()
    check_git_identity()
    marker = DIR / 'PUSH_STATUS.json'
    if marker.exists():
        saved = read(marker)
        remote = git('ls-remote', 'origin', 'refs/heads/main').split()[0]
        if remote != saved['commit']:
            raise RuntimeError('Saved publication does not equal current remote main')
        return saved
    with ex.engine.runner_lock():
        receipt = DIR / 'publication_attempt.json'
        if receipt.exists():
            saved = read(receipt)
            if git('rev-parse', 'HEAD') != saved['commit'] or git('branch', '--show-current') != 'main':
                raise RuntimeError('Interrupted publication commit no longer matches HEAD')
            if git('diff', '--cached', '--name-only', '-z'):
                raise RuntimeError('Index changed after publication commit')
            completed = completion()
            review = read(DIR / 'publication_manifest.json')
            verify_candidates(review['files'])
            commit = saved['commit']
        else:
            review = check()
            completed = review['completion']
            config = ex.engine.read_runtime_config(env_file)
            scan_secrets(review['files'], [v for k, v in config.items() if k.endswith('_KEY')])
            git('fetch', 'origin')
            if git('rev-parse', 'HEAD') != git('rev-parse', 'origin/main'):
                raise RuntimeError('Local HEAD and origin/main differ; no automatic merge or push')
            verify_candidates(review['files'])
            paths = list(review['files'])
            for start in range(0, len(paths), 100):
                git('add', '--', *paths[start:start + 100])
            staged = set(filter(None, git('diff', '--cached', '--name-only', '-z').split('\0')))
            if not staged or not staged <= set(paths):
                raise RuntimeError('Staged files are empty or outside the reviewed allowlist')
            for path in staged:
                if hashlib.sha256(git('show', ':' + path, binary=True)).hexdigest() != review['files'][path]['sha256']:
                    raise RuntimeError('Staged content differs from the reviewed manifest')
            verify_self()
            ex.validate('all')
            recovery.verify()
            verify_candidates(review['files'])
            git('commit', '-m', MESSAGE)
            commit = git('rev-parse', 'HEAD')
            save_new(receipt, dict(commit=commit, message=MESSAGE,
                                  publication_manifest_sha256=sha(DIR / 'publication_manifest.json')))
        git('push', 'origin', 'main')
        remote = git('ls-remote', 'origin', 'refs/heads/main').split()[0]
        if remote != commit:
            raise RuntimeError('Remote main does not match the publication commit')
        lines = (OUT / 'README.md').read_text().splitlines()
        result = dict(pushed=True, commit=commit, completion=completed,
                      readme_first_half='\n'.join(lines[:(len(lines) + 1) // 2]),
                      note='Local publication receipt is intentionally excluded from its own commit')
        save_new(marker, result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--freeze', action='store_true')
    mode.add_argument('--publish', action='store_true')
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env.mainland')
    args = parser.parse_args()
    try:
        result = freeze() if args.freeze else (publish(args.env_file) if args.publish else check())
    except (RuntimeError, ValueError, FileNotFoundError, KeyError) as error:
        print(json.dumps(dict(ready=False, error=str(error), api_called=False), ensure_ascii=False))
        raise SystemExit(2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
