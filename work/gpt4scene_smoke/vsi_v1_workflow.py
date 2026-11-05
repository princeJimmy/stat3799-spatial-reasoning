"""Detached pilot -> budget gate -> test checkpoints -> offline score -> main publication."""
from datetime import datetime
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_v1_inputs as i
import vsi_v1_runtime as r

ROOT, OUT = i.ROOT, i.OUT
REPO = ROOT.parent.parent
EXPECTED_ORIGIN = 'https://github.com/princeJimmy/stat3799-spatial-reasoning.git'


def git(*args):
    return subprocess.check_output(['git','-C',str(REPO),*args])


def result_files():
    for directory, dirs, names in os.walk(OUT):
        dirs[:] = [n for n in dirs if n not in ('local_data','deps','__pycache__') and not n.startswith('.')]
        for name in names:
            if name=='.gitignore':
                yield Path(directory)/name
            elif not name.startswith(('.', 'workflow_')) and not name.endswith(('.lock','.pid','.tmp','.pyc')):
                yield Path(directory)/name


def publish(message, sources=False):
    if git('branch','--show-current').strip()!=b'main' or git('remote','get-url','origin').decode().strip()!=EXPECTED_ORIGIN:
        raise ValueError('Publication requires the specified main repository')
    if git('diff','--cached','--name-only','-z'):
        raise ValueError('Preexisting staged work; publication stopped')
    head=git('rev-parse','HEAD').strip()
    if git('ls-remote','origin','refs/heads/main').split()[0]!=head:
        raise ValueError('Remote main changed; no automatic merge of running experiment')
    paths=list(result_files())
    if sources:
        paths+=list(ROOT.glob('vsi_v1*.py'))+list(ROOT.glob('test_vsi_v1*.py'))
    secret=r.config()[1].encode()
    credential=re.compile(rb'sk-(?:proj-|svcacct-|ws-)?[A-Za-z0-9_.-]{24,}')
    allowed=[]
    for path in sorted(set(paths)):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>=95*2**20:
            raise ValueError('Unsafe publication file: '+path.name)
        if 'local_data' in path.parts or path.name.startswith('.env') or path.suffix in ('.parquet','.pt','.zip','.mp4'):
            raise ValueError('Dataset/secret excluded from publication: '+path.name)
        content=path.read_bytes()
        if secret in content or credential.search(content):
            raise ValueError('Credential scan rejected publication: '+path.name)
        allowed.append(path.relative_to(REPO).as_posix())
    for start in range(0,len(allowed),128):
        git('add','--',*allowed[start:start+128])
    staged=set(git('diff','--cached','--name-only','-z').decode().split('\0'))-{''}
    if not staged<=set(allowed) or git('diff','--cached','--name-only','--diff-filter=D'):
        raise ValueError('Unexpected publication scope')
    if not staged:
        return head.decode()
    git('commit','-m',message)
    digest=git('rev-parse','HEAD').strip()
    subprocess.run(['git','-C',str(REPO),'push','origin','HEAD:main'],check=True)
    if git('ls-remote','origin','refs/heads/main').split()[0]!=digest:
        raise ValueError('Push verification failed')
    print('Published',digest.decode(),message,flush=True)
    return digest.decode()


def tests(complete=False):
    # Older scorer tests cache imports whose temporary directories are later removed.
    # Separate processes preserve every test unchanged and avoid cross-file contamination.
    names=sorted(p.name for p in ROOT.glob('test_*.py' if complete else 'test_vsi_v1*.py'))
    groups=[[name] for name in names] if complete else [names]
    for group in groups:
        subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',*group],cwd=ROOT,check=True)


def run_chunk(stage):
    stamp=datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')
    path=OUT/f'{stage}_{stamp}.log'
    with path.open('xb') as log:
        result=subprocess.run([sys.executable,'-u','-B','vsi_v1_runtime.py',stage,'--max-questions','50'],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
    r.public_export()
    print(stage,'exit',result.returncode,'log',path.name,flush=True)
    publish(f'Record VSI {stage} checkpoint (exit {result.returncode})')
    return result.returncode


def main():
    with (OUT/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        r.require_preregistered()
        tests()
        for stage in ('pilot','test'):
            i.load_plan(stage)
        print('Frozen files verified; running pilot first',flush=True)
        if not (OUT/'pilot_gate.json').exists():
            code=run_chunk('pilot')
            if code:return code
            gate=r.pilot_gate()
            publish('Record VSI pilot parsing and cost gate')
        else:
            gate=i.read(OUT/'pilot_gate.json')
        if not gate['passed']:
            print('STOP: preregistered pilot gate failed; no test requests',flush=True)
            return 3
        while True:
            plan=i.load_plan('test',verify_images=False)
            states=r.stage_counts(plan)
            print('Test counts',states,flush=True)
            if sum(states.get(k,0) for k in ('ok','transport_failure'))==len(plan['cells']):break
            code=run_chunk('test')
            if code:return code
        import vsi_v1_analysis as analysis
        if not (OUT/'scores.json').exists():
            analysis.analyze()
        tests(complete=True)
        publish('Score preregistered VSI ScanNet factorial experiment')
        print('VSI workflow completed',flush=True)
        return 0


if __name__=='__main__':
    raise SystemExit(main())
