"""Operational recovery for GitHub push outages; frozen experiment modules unchanged.

Local checkpoint commits are mandatory; a transient failed fast-forward push does
not block the next chunk. No model requests, prompts, plans or scoring are changed.
"""
from datetime import datetime
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_v1_inputs as i
import vsi_v1_runtime as r
import vsi_v1_workflow as w

OUT, ROOT = i.OUT, i.ROOT


def stamp():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')


def verify():
    record=i.read(OUT/'PUBLICATION_RECOVERY_FROZEN.json')
    for path,digest in record['sources'].items():
        if i.sha(path)!=digest:
            raise ValueError('Recovery code or frozen plan changed')
    r.require_preregistered()


def local_checkpoint(message):
    verify()
    if w.git('branch','--show-current').strip()!=b'main' or w.git('remote','get-url','origin').decode().strip()!=w.EXPECTED_ORIGIN:
        raise ValueError('Unexpected publication branch/origin')
    if w.git('diff','--cached','--name-only','-z'):
        raise ValueError('Unrelated staged work; stop')
    paths=list(w.result_files())+[Path(__file__).resolve(),ROOT/'test_vsi_v1_recovery.py']
    secret=r.config()[1].encode()
    pattern=re.compile(rb'sk-(?:proj-|svcacct-|ws-)?[A-Za-z0-9_.-]{24,}')
    allowed=[]
    for path in sorted(set(paths)):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>=95*2**20:
            raise ValueError('Unsafe checkpoint file')
        if 'local_data' in path.parts or path.name.startswith('.env') or path.suffix in ('.parquet','.pt','.zip','.mp4'):
            raise ValueError('Dataset/credential file prohibited')
        body=path.read_bytes()
        if secret in body or pattern.search(body):
            raise ValueError('Credential scan failed')
        allowed.append(path.relative_to(w.REPO).as_posix())
    for start in range(0,len(allowed),128):
        w.git('add','--',*allowed[start:start+128])
    staged=set(w.git('diff','--cached','--name-only','-z').decode().split('\0'))-{''}
    if not staged<=set(allowed) or w.git('diff','--cached','--name-only','--diff-filter=D'):
        raise ValueError('Unexpected staged change')
    if staged:w.git('commit','-m',message)
    digest=w.git('rev-parse','HEAD').decode().strip()
    print('Local checkpoint',digest,flush=True)
    return digest


def push_checkpoint():
    """Normal fast-forward only. Divergence stops; remote service failure is retained."""
    head=w.git('rev-parse','HEAD').strip()
    try:
        remote=w.git('ls-remote','origin','refs/heads/main').split()[0]
    except subprocess.CalledProcessError as exc:
        i.save(OUT/'events'/f'push_unavailable_{stamp()}.json',dict(operation='ls-remote',returncode=exc.returncode))
        return False
    if remote==head:return True
    ancestor=subprocess.run(['git','merge-base','--is-ancestor',remote.decode(),head.decode()],cwd=ROOT,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if ancestor.returncode:
        raise ValueError('Remote branch is not an ancestor; no automatic merge/force push')
    proc=subprocess.run(['git','-C',str(w.REPO),'push','origin','HEAD:main'],capture_output=True,text=True)
    record=dict(at=stamp(),head=head.decode(),remote_before=remote.decode(),returncode=proc.returncode,
                stdout=proc.stdout,stderr=proc.stderr)
    i.save(OUT/'events'/f'push_attempt_{record["at"]}.json',record)
    print('Push return code',proc.returncode,flush=True)
    if proc.returncode:return False
    return w.git('ls-remote','origin','refs/heads/main').split()[0]==head


def run_chunk():
    verify()
    path=OUT/f'test_recovery_{stamp()}.log'
    with path.open('xb') as stream:
        proc=subprocess.run([sys.executable,'-u','-B','vsi_v1_runtime.py','test','--max-questions','50'],cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
    r.public_export()
    local_checkpoint(f'Record VSI test checkpoint after publication recovery (exit {proc.returncode})')
    push_checkpoint()
    print('Chunk exit',proc.returncode,path.name,flush=True)
    return proc.returncode


def main():
    with (OUT/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        verify()
        if not i.read(OUT/'pilot_gate.json')['passed']:
            raise ValueError('Pilot gate failed')
        w.tests()
        local_checkpoint('Record GitHub publication recovery without experiment changes')
        push_checkpoint()
        while True:
            plan=i.load_plan('test',verify_images=False)
            states=r.stage_counts(plan)
            print('Test counts',states,flush=True)
            if sum(states.get(s,0) for s in ('ok','transport_failure'))==len(plan['cells']):break
            code=run_chunk()
            if code:return code
        import vsi_v1_analysis as a
        if not (OUT/'scores.json').exists():a.analyze()
        w.tests(complete=True)
        local_checkpoint('Score preregistered VSI ScanNet factorial experiment')
        if not push_checkpoint():
            print('VSI scoring completed; final push pending due to remote error',flush=True)
            return 4
        print('VSI workflow completed',flush=True)
        return 0


if __name__=='__main__':
    raise SystemExit(main())
