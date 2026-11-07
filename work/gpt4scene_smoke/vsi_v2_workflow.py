"""Detached, single-instance v2 pilot -> gate -> test -> scoring -> checked publication."""
from datetime import datetime
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_v2_inputs as i
import vsi_v2_runtime as r

ROOT,OUT=i.ROOT,i.OUT
REPO=ROOT.parent.parent
ORIGIN='https://github.com/princeJimmy/stat3799-spatial-reasoning.git'


def stamp():return datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')


def git(*args):return subprocess.check_output(['git','-C',str(REPO),*args],timeout=60)


def result_files():
    for directory,dirs,names in os.walk(OUT):
        dirs[:]=[n for n in dirs if n not in ('local_data','deps','__pycache__') and not n.startswith('.')]
        for name in names:
            if name=='.gitignore':yield Path(directory)/name
            elif not name.startswith(('.','workflow_')) and not name.endswith(('.lock','.pid','.tmp','.pyc','.part')):
                yield Path(directory)/name


def local_checkpoint(message):
    if git('branch','--show-current').strip()!=b'main' or git('remote','get-url','origin').decode().strip()!=ORIGIN:raise ValueError('Unexpected repository or branch')
    if git('diff','--cached','--name-only','-z'):raise ValueError('Unrelated staged work; stop')
    paths=list(result_files())+list(ROOT.glob('vsi_v2*.py'))+list(ROOT.glob('test_vsi_v2*.py'))
    secret=r.config()[1].encode();pattern=re.compile(rb'sk-(?:proj-|svcacct-|ws-)?[A-Za-z0-9_.-]{24,}')
    allowed=[]
    for path in sorted(set(paths)):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>=95*2**20:raise ValueError('Unsafe checkpoint file: '+path.name)
        if 'local_data' in path.parts or path.name.startswith('.env') or path.suffix.lower() in ('.parquet','.pt','.zip','.mp4','.avi','.mov'):
            raise ValueError('Dataset or credential prohibited: '+path.name)
        if path.suffix.lower() in ('.jpg','.png') and path.name!='frame_contact_sheet.jpg':raise ValueError('Only aggregate QA contact sheet can be published')
        body=path.read_bytes()
        if secret in body or pattern.search(body):raise ValueError('Credential scan failed: '+path.name)
        allowed.append(path.relative_to(REPO).as_posix())
    for start in range(0,len(allowed),128):git('add','--',*allowed[start:start+128])
    staged=set(git('diff','--cached','--name-only','-z').decode().split('\0'))-{''}
    if not staged<=set(allowed) or git('diff','--cached','--name-only','--diff-filter=D'):raise ValueError('Unexpected staged change')
    if staged:git('commit','-m',message)
    head=git('rev-parse','HEAD').decode().strip();print('Local checkpoint',head,message,flush=True)
    return head


def push_checkpoint():
    head=git('rev-parse','HEAD').strip()
    try:remote=git('ls-remote','origin','refs/heads/main').split()[0]
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
        i.save(OUT/'events'/f'push_unavailable_{stamp()}.json',dict(operation='ls-remote',error_type=type(exc).__name__))
        return False
    if remote==head:return True
    check=subprocess.run(['git','merge-base','--is-ancestor',remote.decode(),head.decode()],cwd=ROOT,capture_output=True)
    if check.returncode:raise ValueError('Remote main diverged; no automatic merge or force push')
    try:
        proc=subprocess.run(['git','-C',str(REPO),'push','origin','HEAD:main'],capture_output=True,text=True,timeout=60)
        record=dict(at=stamp(),head=head.decode(),remote_before=remote.decode(),returncode=proc.returncode,stdout=proc.stdout,stderr=proc.stderr)
    except subprocess.TimeoutExpired:
        record=dict(at=stamp(),head=head.decode(),remote_before=remote.decode(),error_type='TimeoutExpired',returncode=None)
    i.save(OUT/'events'/f'push_attempt_{record["at"]}.json',record)
    print('Push return code',record['returncode'],flush=True)
    if record['returncode']!=0:return False
    try:return git('ls-remote','origin','refs/heads/main').split()[0]==head
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired):return False


def tests(complete=False):
    names=sorted(p.name for p in ROOT.glob('test_*.py' if complete else 'test_vsi_v2*.py'))
    # Existing legacy scorer tests require import isolation, as already documented in v1.
    groups=[[name] for name in names] if complete else [names]
    for group in groups:
        subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',*group],cwd=ROOT,check=True)


def run_chunk(stage):
    path=OUT/f'{stage}_{stamp()}.log'
    with path.open('xb') as stream:
        proc=subprocess.run([sys.executable,'-u','-B','vsi_v2_runtime.py',stage,'--max-questions','50'],cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
    r.public_export()
    local_checkpoint(f'Record VSI v2 {stage} checkpoint (exit {proc.returncode})')
    push_checkpoint()
    print('Chunk exit',proc.returncode,path.name,flush=True)
    return proc.returncode


def main():
    with (OUT/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        r.require_preregistered();tests()
        for stage in ('pilot','test'):i.load_plan(stage)
        if not (OUT/'pilot_gate.json').exists():
            code=run_chunk('pilot')
            if code:return code
            gate=r.pilot_gate();local_checkpoint('Record VSI v2 pilot parsing and budget gate');push_checkpoint()
        else:gate=i.read(OUT/'pilot_gate.json')
        if not gate['passed']:
            print('STOP: pilot gate failed; no test requests',flush=True)
            return 3
        while True:
            plan=i.load_plan('test',verify_images=False);states=r.stage_counts(plan)
            print('Test counts',states,flush=True)
            if sum(states.get(key,0) for key in ('ok','transport_failure'))==len(plan['cells']):break
            code=run_chunk('test')
            if code:return code
        import vsi_v2_analysis as analysis
        if not (OUT/'scores.json').exists():analysis.analyze()
        tests(complete=True)
        i.save(OUT/'completion.json',dict(at=stamp(),all_tests_passed=True,test_counts=states,status='scored_and_validated'))
        local_checkpoint('Score VSI v2 new-question replication and raw-video baselines')
        if not push_checkpoint():
            print('Scoring completed; final push pending',flush=True);return 4
        print('VSI v2 completed',flush=True)
        return 0


if __name__=='__main__':raise SystemExit(main())
