"""Detached metric confirmation workflow: frozen pilot -> fixed gate -> formal -> score/test/publish."""
import argparse
from datetime import datetime
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_metric_confirm_v2_inputs as i
import vsi_metric_confirm_v2_runtime as r

ROOT,OUT=i.ROOT,i.OUT
REPO=ROOT.parent.parent


def stamp():return datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')


def git(*args):return subprocess.check_output(['git','-C',str(REPO),*args],timeout=60)


def paths():
    for directory,dirs,names in os.walk(OUT):
        dirs[:]=[d for d in dirs if d not in ('local_data','deps','__pycache__') and not d.startswith('.')]
        for name in names:
            if name=='.gitignore':yield Path(directory)/name
            elif not name.startswith(('.','workflow_')) and not name.endswith(('.lock','.pid','.pyc','.tmp','.part')):yield Path(directory)/name
    yield from ROOT.glob('vsi_metric_confirm_v2*.py')
    yield from ROOT.glob('test_vsi_metric_confirm_v2*.py')


def checkpoint(message):
    if git('branch','--show-current').strip()!=b'main':raise ValueError('Requires main')
    if git('remote','get-url','origin').decode().strip()!='https://github.com/princeJimmy/stat3799-spatial-reasoning.git':raise ValueError('Unexpected remote')
    if git('diff','--cached','--name-only','-z'):raise ValueError('Unrelated staged work; do not commit')
    secrets=[]
    for line in (ROOT/'.env').read_text().splitlines():
        key,sep,value=line.removeprefix('export ').partition('=')
        if sep and ('KEY' in key.upper() or 'TOKEN' in key.upper()):
            value=value.strip().strip('\"\'')
            if value:secrets.append(value.encode())
    pattern=re.compile(rb'sk-(?:proj-|svcacct-|ws-)?[A-Za-z0-9_.-]{24,}')
    allowed=[]
    for path in sorted(set(paths())):
        if path.is_symlink() or not path.is_file() or path.stat().st_size>=95*2**20:raise ValueError('Unsafe publication file')
        if path.name.startswith('.env') or (path.suffix.lower() in ('.jpg','.png','.pt','.parquet','.mp4','.zip') and path != OUT/'frame_contact_sheet.jpg'):raise ValueError('Data publication forbidden')
        body=path.read_bytes()
        if any(secret in body for secret in secrets) or pattern.search(body):raise ValueError('Secret scan failed: '+path.name)
        allowed.append(path.relative_to(REPO).as_posix())
    for n in range(0,len(allowed),128):git('add','--',*allowed[n:n+128])
    staged=set(git('diff','--cached','--name-only','-z').decode().split('\0'))-{''}
    if not staged<=set(allowed) or git('diff','--cached','--name-only','--diff-filter=D'):raise ValueError('Unexpected staged result')
    if staged:git('commit','-m',message)
    print('Checkpoint',git('rev-parse','HEAD').decode().strip(),flush=True)


def push():
    git('push','origin','HEAD:main')
    head=git('rev-parse','HEAD').strip()
    if git('ls-remote','origin','refs/heads/main').split()[0]!=head:raise ValueError('Push verification failed')
    return head.decode()


def tests(complete=False):
    files=sorted(ROOT.glob('test_*.py' if complete else 'test_vsi_metric_confirm_v2*.py'))
    logdir=OUT/'events'/('tests_'+stamp());logdir.mkdir(parents=True)
    for path in files:
        with (logdir/(path.stem+'.log')).open('xb') as log:
            proc=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',path.name],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        if proc.returncode:raise ValueError('Offline tests failed: '+path.name)
    i.save(logdir/'summary.json',dict(files=len(files),all_passed=True))


def chunk(stage):
    path = OUT / f'{stage}_{stamp()}.log'
    with path.open('xb') as log:
        proc = subprocess.run([sys.executable, '-u', '-B', 'vsi_metric_confirm_v2_runtime.py', stage,
            '--max-questions', '50'], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    r.public_export()
    checkpoint(f'Record VSI metric confirmation {stage} checkpoint (exit {proc.returncode})')
    push()
    print('Chunk', stage, 'exit', proc.returncode, path.name, flush=True)
    return proc.returncode


def close_run(reason):
    starts = list((r.PRIVATE / 'attempt_starts').glob('*.json'))
    attempts = list((r.PRIVATE / 'attempts').glob('*.json'))
    if {p.name for p in starts} != {p.name for p in attempts}:
        raise ValueError('Unsettled attempts; cannot close or score')
    plans = {phase: i.load_plan(phase, False) for phase in ('pilot', 'baseline', 'hint')}
    files = starts + attempts + list((r.PRIVATE / 'responses').glob('*.json'))
    closure = dict(at=r.engine.now(), reason=reason, attempts=len(attempts),
        counts={phase: r.stage_counts(plan) for phase, plan in plans.items()},
        record_hashes={str(p): i.sha(p) for p in files})
    i.save(OUT / 'RUN_CLOSED.json', closure)
    return closure


def stopped_report(reason):
    ledger = i.read(r.PRIVATE / 'budget_ledger.json')
    note = '# vsi_metric_confirm_v2 停止记录\n\n原因：' + reason + '\n\n' + str(ledger) + '\n'
    i.text(OUT / 'PAUSE_NOTE.md', note)
    i.text(OUT / 'README.md', '# vsi_metric_confirm_v2 试跑停止\n\n' + reason + '\n\n'
        '尚未发出正式测试请求，没有读取参考答案或计算测试得分。全部尝试记录保留。\n\n'
        f'已知usage估价¥{ledger["known_settled_cny"]:.6f}；未知预留¥{ledger["uncertain_reserve_cny"]:.6f}；预算占用¥{ledger["budget_exposure_cny"]:.6f}/¥12。\n\n'
        '详细10格试跑结果和费用估计见PILOT.md。\n')


def main():
    with (OUT / '.workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (OUT/'RUN_CLOSED.json').exists():
            print('Run already closed; no requests.',flush=True)
            return 0
        r.require_preregistered()
        tests()
        for phase in ('pilot','baseline','hint'):i.load_plan(phase)
        if not (OUT/'pilot_gate.json').exists():
            while not r.terminal(i.load_plan('pilot',False)):
                code=chunk('pilot')
                if code:return code
            gate=r.pilot_gate()
            checkpoint('Record metric confirmation pilot and fixed cost gate')
            push()
        else:gate=i.read(OUT/'pilot_gate.json')
        if not gate['passed']:
            stopped_report('Pilot gate failed; no formal requests or reference access')
            close_run('pilot_gate_failed')
            checkpoint('Stop metric confirmation at preregistered pilot gate')
            print('Stopped',push(),flush=True)
            return 3
        for phase in ('baseline','hint'):
            while not r.terminal(i.load_plan(phase,False)):
                code=chunk(phase)
                if code:
                    ledger=i.read(r.PRIVATE/'budget_ledger.json')
                    i.text(OUT/('PAUSE_NOTE_'+stamp()+'.md'),'# Metric confirmation pause\n\n'+str(ledger)+'\nNo scoring; records preserved.\n')
                    checkpoint('Preserve metric confirmation paused state')
                    push()
                    return code
        close_run('all_registered_phases_finished')
        import vsi_metric_confirm_v2_analysis as analysis
        analysis.analyze()
        tests(complete=True)
        i.save(OUT/'completion.json',dict(at=r.engine.now(),status='complete',all_tests_passed=True))
        checkpoint('Score held-out metric confirmation with three Holm-adjusted hypotheses')
        print('Completed',push(),flush=True)
        return 0


def start():
    r.require_preregistered()
    with (OUT / '.start.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pidfile = OUT / 'run.pid'
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError('Recorded PID exists; do not launch twice')
        log = OUT / f'workflow_{stamp()}.log'
        with log.open('xb') as stream:
            process = subprocess.Popen(['/usr/bin/nohup', '/usr/bin/caffeinate', '-dimsu', sys.executable,
                '-u', '-B', str(Path(__file__).resolve()), 'run'], cwd=ROOT, stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        pidfile.write_text(str(process.pid) + '\n')
        i.save(OUT / 'events' / f'launch_{stamp()}.json', dict(at=r.engine.now(), pid=process.pid,
            log=str(log), workers=4, budget_cny=12))
        print(dict(pid=process.pid, log=str(log)), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'run'))
    a = parser.parse_args()
    if a.action == 'start':
        start()
    else:
        raise SystemExit(main())

