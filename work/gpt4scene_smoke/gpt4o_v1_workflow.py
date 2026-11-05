"""Run the registered GPT-4o stages and publish their results on main."""
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_v1'
REPO = ROOT.parent.parent
EXPECTED_ORIGIN = 'https://github.com/princeJimmy/stat3799-spatial-reasoning.git'


def git(*args):
    return subprocess.check_output(['git', '-C', str(REPO), *args])


def check_git():
    if git('branch', '--show-current').strip() != b'main' or git('remote', 'get-url', 'origin').decode().strip() != EXPECTED_ORIGIN:
        raise RuntimeError('Publication requires the registered main repository')
    if git('diff', '--cached', '--name-only', '-z'):
        raise RuntimeError('Unrelated staged work is present')


def result_files():
    for directory, subdirectories, files in os.walk(OUT):
        subdirectories[:] = [n for n in subdirectories if n not in ('deps', '__pycache__') and not n.startswith('.')]
        for name in files:
            if name.startswith(('.', 'workflow_')) or name.endswith(('.lock', '.tmp', '.pid', '.pyc')):
                continue
            yield Path(directory) / name


def publish(paths, message):
    check_git()
    local = git('rev-parse', 'HEAD').split()[0]
    remote = git('ls-remote', 'origin', 'refs/heads/main').split()[0]
    if local != remote:
        raise RuntimeError('GitHub main differs from local HEAD')
    key_line = re.search(rb'(?m)^OPENAI_API_KEY=([^\r\n]+)', (ROOT / '.env').read_bytes())
    if key_line is None:
        raise RuntimeError('Cannot perform credential scan')
    key = key_line.group(1)
    credential_shape = re.compile(rb'sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{24,}')
    allowed = []
    for path in sorted(set(paths)):
        if path.is_symlink() or not path.is_file() or path.stat().st_size >= 95 * 2**20:
            raise RuntimeError(f'Unsafe or oversized publication file: {path.name}')
        content = path.read_bytes()
        if key in content or credential_shape.search(content):
            raise RuntimeError(f'Credential scan rejected {path.name}')
        allowed.append(path.relative_to(REPO).as_posix())
    for start in range(0, len(allowed), 128):
        git('add', '--', *allowed[start:start + 128])
    staged = set(git('diff', '--cached', '--name-only', '-z').decode().split('\0')) - {''}
    if not staged <= set(allowed) or git('diff', '--cached', '--name-only', '--diff-filter=D'):
        raise RuntimeError('Unexpected publication scope')
    if not staged:
        return local.decode()
    git('commit', '-m', message)
    sha = git('rev-parse', 'HEAD').split()[0]
    subprocess.run(['git', '-C', str(REPO), 'push', 'origin', 'HEAD:main'], check=True)
    if git('ls-remote', 'origin', 'refs/heads/main').split()[0] != sha:
        raise RuntimeError('GitHub main did not verify the pushed commit')
    print(f'Published {sha.decode()} — {message}', flush=True)
    return sha.decode()


def run_stage(stage):
    now = datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')
    log = OUT / f'{stage}_{now}.log'
    with log.open('xb') as stream:
        result = subprocess.run([sys.executable, '-u', '-B', 'gpt4o_v1_runner.py', stage], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
    print(f'Stage {stage} exited {result.returncode}. See {log.name}', flush=True)
    publish(result_files(), f'Record GPT-4o {stage} stage (exit {result.returncode})')
    return result.returncode


def tests():
    files = sorted(path.name for path in ROOT.glob('test_gpt4o_v1*.py'))
    if not files:
        raise RuntimeError('No GPT-4o tests found')
    subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *files], cwd=ROOT, check=True)


def main():
    check_git()
    tests()
    source = sorted(ROOT.glob('gpt4o_v1_*.py')) + sorted(ROOT.glob('test_gpt4o_v1*.py'))
    publish(source, 'Add GPT-4o replication runner and offline scorer')
    for stage in ('pilot', '4', '8'):
        code = run_stage(stage)
        if code:
            return code
    optional = run_stage('bev')
    if optional not in (0, 3, 4):
        return optional
    subprocess.run([sys.executable, '-u', '-B', 'gpt4o_v1_analysis.py'], cwd=ROOT, check=True)
    tests()
    publish(result_files(), 'Score preregistered GPT-4o marker replication')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
