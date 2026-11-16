"""Continue the amended Kimi experiment through its published seals, tests and report."""
import argparse
import fcntl
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import routed_confirm_kimi_v1_revised as r
import routed_confirm_kimi_v1_transport as transport
import routed_confirm_kimi_v1_calibration as cal
import routed_confirm_kimi_v1_confirmation as confirm
import routed_confirm_kimi_v1_report as report

HERE=Path(__file__).resolve()
PREFIX='work/gpt4scene_smoke/results/routed_confirm_kimi_v1/'
SECRET=re.compile(rb'(?:sk-(?:ws-|proj-)?[A-Za-z0-9._-]{25,}|Bearer\s+[A-Za-z0-9._-]{22,}|data:image/[^;]+;base64,[A-Za-z0-9+/]{80})')


def git(*args):
    return subprocess.check_output(['git',*args],cwd=r.ROOT)


def publish(message,paths):
    """Commit exactly this experiment's staged snapshot; never add other project files."""
    r.require(git('branch','--show-current').strip()==b'main','Expected main')
    remote=git('remote','get-url','origin').decode().strip().removesuffix('.git')
    r.require(remote in ('https://github.com/princeJimmy/stat3799-spatial-reasoning',
                         'git@github.com:princeJimmy/stat3799-spatial-reasoning'),'Unexpected remote')
    selected=[]
    for p in paths:
        r.require(p.resolve().is_relative_to(r.OUT) and not p.resolve().is_relative_to(r.OUT/'local_data'),
                  'Publish path outside experiment results')
        r.require(p.is_file() and p.suffix in ('.md','.json','.sha256'),'Unexpected artifact')
        if SECRET.search(p.read_bytes()):raise ValueError('Credential or image bytes in '+p.name)
        selected.append(str(p.relative_to(r.ROOT)))
    if not selected:return
    with tempfile.NamedTemporaryFile(dir=r.LOCAL) as names:
        names.write(('\0'.join(selected)+'\0').encode())
        names.flush()
        spec=['--pathspec-from-file='+names.name,'--pathspec-file-nul']
        git('add',*spec)
        files=git('diff','--cached','--name-only','-z').decode().split('\0')
        scoped={PREFIX+str(p.relative_to(r.OUT)) for p in paths}
        r.require(set(filter(None,files))<=scoped,'Unrelated staged changes; defer publishing')
        if any(files):
            git('diff','--cached','--check')
            git('commit','--only','-m',message,*spec)
    git('push','origin','main')
    rev=git('rev-parse','HEAD').decode().strip()
    r.require(git('rev-parse','origin/main').decode().strip()==rev,'Push not acknowledged')
    print('Published',rev,message,flush=True)


def artifacts():
    paths=[]
    for p in sorted(r.AM.rglob('*')):
        if p.is_file() and p.suffix in ('.json','.md','.sha256'):
            paths.append(p)
    return paths


def published_closure(stage):
    # Include complete immutable receipts, as well as the phase seal and its sidecar.
    publish('Seal amended Kimi '+stage+' responses before scoring',artifacts())


def running():
    lock_path=r.PRIVATE/'.runner.lock'
    if not lock_path.exists():return False
    with lock_path.open('r') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
        fcntl.flock(f,fcntl.LOCK_UN)
        return False


def wait_stage(stage):
    closed=r.AM/(stage+'_closed.json')
    resumed=False
    last_mark=-1
    old_stops=set(r.read(transport.RECEIPT)['sources'])
    while not closed.exists():
        new_stops=[p for p in r.AM.glob('stop_*.json') if str(p) not in old_stops]
        unknown=list(r.AM.glob('interrupted_*.json'))
        if unknown:raise RuntimeError('Unknown remote completion: '+str(unknown[-1]))
        if new_stops:
            return False
        if (r.AM/'PILOT.json').exists() and not r.read(r.AM/'PILOT.json')['passed']:
            return False
        if not running():
            if resumed:raise RuntimeError('Runner exited without a terminal checkpoint')
            transport.launch(stage)
            resumed=True
            time.sleep(8)
            continue
        cp=r.PUBLIC/'checkpoint.json'
        if cp.exists():
            point=r.read(cp)
            count=point['completed'] if point['phase']==stage else 0
            mark=count//50
            if mark and mark>last_mark and not closed.exists():
                # Copy only records already on disk. New receipts arriving during publication
                # are included in the next snapshot; the live checkpoint pointer is excluded.
                files=[p for p in artifacts() if p.name not in ('checkpoint.json','budget_ledger.json')]
                publish(f'Checkpoint amended Kimi {stage} at {count} terminal cells',files)
                last_mark=mark
        time.sleep(10)
    r.verify_sidecar(closed)
    return True


def tests():
    source=r.OUT/'local_data/regression/run_suite.py'
    r.require(source.is_file(),'Local isolated pytest runner missing')
    reg=source.parent
    pre={p.parent.name for p in reg.glob('*/TESTS.json')}
    subprocess.run([sys.executable,'-B',str(source)],cwd=r.ROOT,check=True)
    reports=[p for p in reg.glob('*/TESTS.json') if p.parent.name not in pre]
    r.require(len(reports)==1,'No unique final pytest run')
    result=r.read(reports[0])
    r.require(result['all_passed'] and result['module_count']==len(list(r.ROOT.glob('test_*.py'))),'Incomplete pytest run')
    actual={str(p.relative_to(r.ROOT)):r.sha(p) for p in sorted(r.ROOT.glob('*routed_confirm_kimi_v1*.py'))}
    r.put(r.AM/'pytest_final.json',dict(result,tested_code_sha256=actual),mutable=True)
    print('Pytest',result['counts'],flush=True)


def workflow():
    transport.verify();cal.analysis_guard()
    r.LOCAL.mkdir(exist_ok=True,parents=True)
    with (r.LOCAL/'workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return stages()


def stages():
    if not wait_stage('development'):
        report.stopped('development');tests()
        publish('Record amended Kimi development stop and outstanding budget',artifacts()+[r.OUT/'README.md'])
        return
    published_closure('development')
    cal.calibrate()
    publish('Freeze Kimi development calibration before the holdout registration',
            [cal.CAL,cal.CAL.with_suffix('.sha256'),r.OUT/'CALIBRATION.md',r.OUT/'CALIBRATION.sha256'])
    cal.preregister()
    publish('Preregister Kimi held-out comparisons after development calibration',
            [r.OUT/'PREREGISTRATION.md',r.OUT/'PREREGISTRATION.sha256'])
    confirm.formal_plan()
    publish('Freeze Kimi holdout request identities, frame order and prompt hashes',
            [r.AM/'formal_plan.json',r.AM/'formal_plan.sha256'])
    if not wait_stage('formal'):
        report.stopped('formal');tests()
        publish('Preserve stopped Kimi holdout requests and budget',artifacts()+[r.OUT/'README.md'])
        return
    published_closure('formal')
    confirm.seal()
    publish('Seal Kimi baseline and routed predictions for both parsers before reading targets',
            [confirm.PRED,confirm.PRED.with_suffix('.sha256'),r.AM/'exclusions.json'])
    confirm.analyze();report.final();tests()
    publish('Report amended Kimi router confirmation and the original-parser sensitivity',
            artifacts()+[r.OUT/'scores.json',r.OUT/'README.md'])
    print('Workflow completed',git('rev-parse','HEAD').decode().strip(),flush=True)


def launch():
    r.committed(HERE,'HEAD');r.committed(HERE,'origin/main')
    log=r.LOCAL/('workflow_'+r.stamp()+'.log')
    with log.open('xb') as f:
        child=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',str(HERE),'run'],
            stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,cwd=r.ROOT,start_new_session=True,close_fds=True)
    r.put(r.LOCAL/'workflow.pid',(str(child.pid)+'\n').encode(),mutable=True)
    print(child.pid,log,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('run','launch'))
    if parser.parse_args().action=='run':workflow()
    else:launch()
