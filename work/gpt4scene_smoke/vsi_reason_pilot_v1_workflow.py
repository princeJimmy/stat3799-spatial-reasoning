"""Detached, locked pilot -> fixed gates -> remaining run -> score/test/publish."""
import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_reason_pilot_v1_inputs as i
import vsi_reason_pilot_v1_runtime as r

ROOT,OUT,REPO=i.ROOT,i.OUT,i.ROOT.parent.parent


def stamp():return datetime.now(ZoneInfo('Asia/Hong_Kong')).strftime('%Y%m%d_%H%M%S_%f')


def git(*args):return subprocess.check_output(['git','-C',str(REPO),*args],timeout=120)


def publish(message,push=True):
    if git('branch','--show-current').strip()!=b'main':raise ValueError('Requires main')
    if git('diff','--cached','--name-only','-z'):raise ValueError('Unrelated staged work')
    files=list(ROOT.glob('vsi_reason_pilot_v1*.py'))+list(ROOT.glob('test_vsi_reason_pilot_v1*.py'))
    for directory,dirs,names in os.walk(OUT):
        dirs[:]=[d for d in dirs if d not in ('local_data','deps','__pycache__') and not d.startswith('.')]
        files.extend(Path(directory)/n for n in names if n=='.gitignore' or
                     (not n.startswith(('.','workflow_')) and not n.endswith(('.pid','.tmp','.lock','.pyc'))))
    pattern=re.compile(rb'sk-(?:proj-|svcacct-|ws-)?[A-Za-z0-9_.-]{24,}')
    endpoint,key=r.config()
    paths=[]
    for p in sorted(set(files)):
        if p.is_symlink() or p.suffix in ('.mp4','.pt','.parquet','.jpg','.png','.zip') or p.name.startswith('.env'):raise ValueError('Forbidden publication file')
        body=p.read_bytes()
        if key.encode() in body or pattern.search(body):raise ValueError('Secret scan failed: '+p.name)
        paths.append(p.relative_to(REPO).as_posix())
    for n in range(0,len(paths),128):git('add','--',*paths[n:n+128])
    staged=set(git('diff','--cached','--name-only','-z').decode().split('\0'))-{''}
    if not staged<=set(paths) or git('diff','--cached','--name-only','--diff-filter=D'):raise ValueError('Unexpected staged changes')
    if staged:git('commit','-m',message)
    if push:
        git('push','origin','HEAD:main')
        if git('ls-remote','origin','refs/heads/main').split()[0]!=git('rev-parse','HEAD').strip():raise ValueError('Push verification failed')
    print('Commit',git('rev-parse','HEAD').decode().strip(),flush=True)


def tests(label):
    path=OUT/'events'/f'tests_{label}_{stamp()}.log'
    with path.open('xb') as stream:
        proc=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider','test_vsi_reason_pilot_v1.py'],
                            cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
    if proc.returncode:raise ValueError('New experiment tests failed; see '+str(path))


def terminal(plan,ids):
    return all(r.engine.state(c) in ('ok','transport_failure') for c in plan['cells'] if c['qid'] in ids)


def chunk(stage):
    path=OUT/f'{stage}_{stamp()}.log'
    with path.open('xb') as stream:
        proc=subprocess.run([sys.executable,'-u','-B','vsi_reason_pilot_v1_runtime.py',stage,'--max-questions','25'],
                            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
    r.public_export()
    publish(f'Record reasoning pilot {stage} checkpoint (exit {proc.returncode})')
    print('Chunk',stage,'exit',proc.returncode,path.name,flush=True)
    return proc.returncode


def stop_report(reason):
    ledger=i.read(r.PRIVATE/'budget_ledger.json') if (r.PRIVATE/'budget_ledger.json').exists() else {}
    plan=i.load_plan(False)
    receipt=dict(at=r.engine.now(),reason=reason,counts=r.all_counts(plan),budget=ledger,reference_values_read=False)
    i.save(OUT/'events'/f'stop_{stamp()}.json',receipt)
    note='# vsi_reason_pilot_v1 停止记录\n\n'+reason+'\n\n'+json.dumps(receipt,ensure_ascii=False,indent=2)+'\n'
    i.text(OUT/f'PAUSE_NOTE_{stamp()}.md',note)
    if not (OUT/'PAUSE_NOTE.md').exists():i.text(OUT/'PAUSE_NOTE.md',note)
    if not (OUT/'README.md').exists():
        i.text(OUT/'README.md','# vsi_reason_pilot_v1：未进入完整效果评估\n\n'+reason+'\n\n'
          '只运行已落盘的开发试跑/正式格，未读取参考答案、未计算正确率。不能报告265题合计MRA或通过判定。全部记录保留，详见PILOT.md与PAUSE_NOTE.md。\n\n'
          f'已知usage估价¥{ledger.get("known_settled_cny",0):.6f}，未知预留¥{ledger.get("uncertain_reserve_cny",0):.6f}，预算占用¥{ledger.get("budget_exposure_cny",0):.6f}/¥30。\n')
    publish('Record reasoning pilot gate or budget stop without scoring')


def close_run():
    starts=list((r.PRIVATE/'attempt_starts').glob('*.json'));attempts=list((r.PRIVATE/'attempts').glob('*.json'))
    if {p.name for p in starts}!={p.name for p in attempts}:raise ValueError('Unsettled attempts; cannot score')
    plan=i.load_plan(False)
    if not terminal(plan,{c['qid'] for c in plan['cells']}):raise ValueError('Incomplete cells; cannot score')
    files=starts+attempts+list((r.PRIVATE/'responses').glob('*.json'))
    i.save(OUT/'RUN_CLOSED.json',dict(at=r.engine.now(),reason='all_1060_cells_terminal',counts=r.all_counts(plan),
           attempts=len(attempts),records={str(p):i.sha(p) for p in files}))


def run():
    with (OUT/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (OUT/'completion.json').exists():return 0
        r.require_plan();tests('start');plan=i.load_plan();selected=i.read(OUT/'selection.json')
        if not (OUT/'pilot_gate.json').exists():
            if not terminal(plan,set(selected['pilot_ids'])) and chunk('pilot'):
                stop_report('试跑运行安全/预算停止，未执行新一轮请求。');return 2
            gate=r.gate();publish('Freeze reasoning pilot usage and parsing gate')
        else:gate=i.read(OUT/'pilot_gate.json')
        if not gate['passed']:
            stop_report('试跑费用或解析/截断门槛未通过；按计划停止，不继续剩余245题。')
            tests('pilot_stop');i.save(OUT/'completion.json',dict(at=r.engine.now(),status='pilot_gate_stop',all_tests_passed=True))
            publish('Validate reasoning pilot stop');return 3
        while not terminal(plan,set(selected['remaining_ids'])):
            if chunk('remaining'):
                stop_report('正式运行安全/预算停止；已完成格不重发，尚未评分。');return 2
        close_run()
        from vsi_reason_pilot_v1_analysis import analyze
        analyze();tests('complete')
        i.save(OUT/'completion.json',dict(at=r.engine.now(),status='complete',all_tests_passed=True))
        publish('Score reasoning list and uniform-frame development comparisons')
        return 0


def start():
    r.require_plan()
    with (OUT/'.start.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pidfile=OUT/'run.pid'
        if pidfile.exists():
            try:os.kill(int(pidfile.read_text()),0)
            except ProcessLookupError:pass
            else:raise ValueError('Recorded process exists; no duplicate launch')
        log=OUT/f'workflow_{stamp()}.log'
        with log.open('xb') as stream:
            child=subprocess.Popen(['/usr/bin/nohup','/usr/bin/caffeinate','-dimsu',sys.executable,'-u','-B',str(Path(__file__).resolve()),'run'],
                                   cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        pidfile.write_text(str(child.pid)+'\n')
        i.save(OUT/'events'/f'launch_{stamp()}.json',dict(at=r.engine.now(),pid=child.pid,log=str(log),workers=4,budget_cny=30))
        print(json.dumps(dict(pid=child.pid,log=str(log))),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('start','run','publish'));a=p.parse_args()
    if a.action=='start':start()
    elif a.action=='publish':publish('Freeze reasoning pilot plan code and input hashes')
    else:raise SystemExit(run())
