"""Cost-authorized continuation; inherited cells and raw attempt IDs never change."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import random
import signal
import subprocess
import sys
from zoneinfo import ZoneInfo

import vsi_reason_pilot_v1_inputs as i
import vsi_reason_pilot_v1_runtime as r
import vsi_reason_pilot_v1_workflow as w

P, ROOT, A = i.OUT, i.ROOT, i.OUT/'amended_run'
COUNTS = dict(zip(i.TASKS,(35,30,14,21)))
THINK = {'TH','THL'}
BUDGET = 40
ORIGINAL = '63b714872ac0cacfb76b730b9a9476ef15792bff'
SCRIPTS = ('vsi_reason_pilot_v1_amended.py','vsi_reason_pilot_v1_amended_analysis.py','test_vsi_reason_pilot_v1_amended.py')
TERMINAL = {'ok','transport_failure'}


def require(ok, message):
    if not ok: raise ValueError(message)


def subset(sel):
    pilot=set(sel['pilot_ids']); selected=set(pilot); rng=random.Random(0); strata={}
    require(len(sel['rows'])==len(set(sel['all_ids']))==265 and len(pilot)==20,'Invalid selection')
    for task in i.TASKS:
        ids={row['id'] for row in sel['rows'] if row['question_type']==task}
        existing=sorted(ids & pilot)
        require(len(existing)==5 and len(ids)==i.COUNTS[task], 'Unexpected input stratum')
        added=rng.sample(sorted(ids-pilot),COUNTS[task]-len(existing))
        strata[task]=dict(pilot_ids=existing,additional_ids=added,n=COUNTS[task]);selected.update(added)
    require(len(selected)==100 and selected<=set(sel['allowed_development_ids']),'Invalid subset')
    return dict(seed=0,task_order=list(i.TASKS),strata=strata,thinking_ids=[q for q in sel['all_ids'] if q in selected],
                pilot_ids=sel['pilot_ids'],counts=COUNTS,selection_sha256=i.sha(P/'selection.json'),reference_values_read=False)


def included(cells, ids):
    return [c for c in cells if c['config'] in ('U32','U64') or (c['config'] in THINK and c['qid'] in ids)]


def old_amendment():
    history=i.read(P/'AMENDMENT_FREEZE.json')['sources']
    for path,h in history.items():
        p=ROOT/path
        if p==P/'AMENDMENT.md':
            archived=A/'pilot_snapshot/AMENDMENT.md'
            require(i.sha(archived)==h and p.read_bytes().startswith(archived.read_bytes()), 'First amendment byte history changed')
        else:require(i.sha(p)==h,'First amendment code changed')


def pilot_integrity():
    result=i.read(P/'FINAL_VALIDATION.json')
    for name,h in result['raw_records_preserved'].items():
        require(i.sha(r.PRIVATE/name)==h,'Original pilot dispatch or response changed: '+name)
    require(result['completed']==80 and result['attempts']==92 and result['unsettled_attempts']==0, 'Unexpected original pilot')


def freeze():
    old_amendment(); pilot_integrity();plan=i.load_plan();sel=i.read(P/'selection.json');sub=subset(sel)
    require(len(list((r.PRIVATE/'responses').glob('*.json')))==80 and len(list((r.PRIVATE/'attempt_starts').glob('*.json')))==92,'Freeze must precede resumed dispatch')
    require(not (P/'RUN_CLOSED.json').exists() and not (P/'scores.json').exists(),'Unexpected prior scoring')
    i.save(P/'thinking_subset.json',sub);i.text(P/'thinking_subset.sha256',i.sha(P/'thinking_subset.json')+'  thinking_subset.json\n')
    cells=included(plan['cells'],set(sub['thinking_ids']));scope=Counter(c['config'] for c in cells)
    require(scope=={'TH':100,'THL':100,'U32':265,'U64':265},'Scope changed')
    refs=[dict(cell_id=c['cell_id'],qid=c['qid'],config=c['config'],cell_sha256=c['cell_sha256']) for c in cells]
    i.save(A/'request_cells.json',dict(cells=refs,total=730,pilot_complete=80,remaining=650,budget_cny=40,original_freeze=i.sha(P/'freeze.json'),source='unchanged original cells'))
    gate=i.read(P/'pilot_gate.json');remaining={c:sum(((COUNTS[t] if c in THINK else i.COUNTS[t])-5)*val['mean_known_cost_per_cell_cny'] for t,val in gs.items()) for c,gs in gate['groups'].items()}
    i.save(A/'estimate.json',dict(old_gate_passed=gate['passed'],known_pilot=gate['pilot_known_cny'],unknown_pilot=gate['pilot_unknown_cny'],remaining_known_estimates=remaining,projected_total=gate['pilot_known_cny']+gate['pilot_unknown_cny']+sum(remaining.values()),new_unknown_charges_not_forecast=True,budget_cny=BUDGET))
    files=[ROOT/s for s in SCRIPTS]+[P/s for s in ('PLAN.md','freeze.json','freeze.sha256','AMENDMENT.md','AMENDMENT_FREEZE.json','thinking_subset.json','thinking_subset.sha256','selection.json','FINAL_VALIDATION.json','pilot_gate.json','analysis_manifest.json')]+[A/'request_cells.json',A/'estimate.json']+list(f for f in (A/'pilot_snapshot').rglob('*') if f.is_file())
    files.extend(ROOT/x for x in ('vsi_reason_pilot_v1_usage.py','vsi_reason_pilot_v1_workflow.py','vsi_reason_pilot_v1_runtime.py','vsi_reason_pilot_v1_analysis.py'))
    i.save(A/'freeze.json',dict(sources={p.relative_to(ROOT).as_posix():i.sha(p) for p in sorted(set(files))},baseline_commit=ORIGINAL,budget_cny=BUDGET,
       original_plan_sha256=i.sha(P/'PLAN.md'),subset_sha256=i.sha(P/'thinking_subset.json'),scope=dict(scope),new_requests_at_freeze=0,reference_values_read=False,scores_computed=False))
    i.text(A/'freeze.sha256',i.sha(A/'freeze.json')+'  freeze.json\n')
    print('Frozen 730 cells: 80 reused and 650 new;',i.sha(P/'thinking_subset.json'),flush=True)


def verified(images=False, pushed=False):
    plan=i.load_plan(images);old_amendment();pilot_integrity()
    require(i.sha(A/'freeze.json')==(A/'freeze.sha256').read_text().split()[0],'Amended freeze changed')
    f=i.read(A/'freeze.json')
    for name,h in f['sources'].items():require(i.sha(ROOT/name)==h,'Frozen amendment source changed: '+name)
    s=i.read(P/'thinking_subset.json');require(s==subset(i.read(P/'selection.json')),'Subset no longer reproducible')
    cells=included(plan['cells'],set(s['thinking_ids'])); expected=i.read(A/'request_cells.json')['cells']
    require([{k:c[k] for k in ('cell_id','qid','config','cell_sha256')} for c in cells]==expected,'Amended cell roster changed')
    if pushed:
        for name in ('AMENDMENT.md','thinking_subset.json','amended_run/freeze.json','amended_run/freeze.sha256'):
            for revision in ('HEAD','origin/main'):
                data=subprocess.check_output(['git','show',f'{revision}:./results/vsi_reason_pilot_v1/{name}'],cwd=ROOT)
                require((P/name).read_bytes()==data,'Amendment must be pushed before dispatch')
    return plan,cells,f


def status(cells):
    return {c:dict(Counter(r.engine.state(x) for x in cells if x['config']==c)) for c in i.CONDITIONS}


def pending(cells):
    return [c for c in cells if r.engine.state(c) not in TERMINAL]


def verify_scope(cells):
    allowed={c['cell_id']:c['cell_sha256'] for c in cells}
    unknown=[];starts={p.name:p for p in (r.PRIVATE/'attempt_starts').glob('*.json')};attempts={p.name for p in (r.PRIVATE/'attempts').glob('*.json')}
    require(not attempts-starts.keys(),'Attempt without dispatch record')
    for name,p in starts.items():
        a=i.read(p);require(allowed.get(a['cell_id'])==a['cell_sha256'],'Dispatch outside frozen scope or wrong hash')
        if name not in attempts:unknown.append(dict(cell_id=a['cell_id'],attempt=a['attempt'],started_at=a['started_at'],reserve_microcny=a['reserved_cost_microcny'],status='unknown_completion'))
    if unknown:
        i.save(A/'events'/('interrupted_'+w.stamp()+'.json'),dict(at=r.engine.now(),unknown=unknown));raise ValueError('Unsettled dispatch; preserved without reissue')
    for path in (r.PRIVATE/'responses').glob('*.json'):require(path.stem in allowed,'Response outside authorized roster')
    for c in cells:require(r.engine.state(c) not in ('unknown_dispatch','invalid_attempt_log','invalid_response_log'),'Invalid prior cell log')


class AmendedClient(r.Client):
    def budget_snapshot(self):return dict(super().budget_snapshot(),budget_cny=BUDGET)


def activate_budget():
    r.engine.BUDGET_MICROCNY=BUDGET*1_000_000
    # The inherited admission atomically checks BUDGET_MICROCNY but labels its stop receipt with the old literal 30.
    def write(path,value,replace=False):
        if Path(path)==r.PRIVATE/'budget_stop.json':value=dict(value,budget_cny=BUDGET)
        return r.base.raw_write(path,value,replace)
    r.engine.write=write


def worker():
    sys.addaudithook(r.InferenceGuard());activate_budget()
    with r.engine.runner_lock():
        r.require_plan();plan,cells,f=verified(True,True);verify_scope(cells)
        jobs=pending(cells);ids=set(list(dict.fromkeys(c['qid'] for c in jobs))[:25]); jobs=[c for c in jobs if c['qid'] in ids]
        if not jobs:return 0
        endpoint,key=r.config();require(endpoint==plan['endpoint'],'Frozen Beijing endpoint differs')
        guard_sources=dict(plan['sources']);guard_sources.update({str(ROOT/path):h for path,h in f['sources'].items()})
        for path in (A/'freeze.json',A/'freeze.sha256',P/'freeze.json',P/'freeze.sha256',i.LOCAL/'request_plan.json'):
            guard_sources[str(path)]=i.sha(path)
        client=AmendedClient(endpoint,key,r.base.FrozenGuard(guard_sources)); signal.signal(signal.SIGTERM,r.stop_handler);signal.signal(signal.SIGINT,r.stop_handler)
        batch=w.stamp();base_counts=status(cells);counts={c:Counter(v) for c,v in base_counts.items()}
        initial={c['cell_id']:r.engine.state(c) for c in jobs};r.write(r.PRIVATE/'batches'/f'amended_{batch}_start.json',dict(stage='amended',at=r.engine.now(),workers=client.limit,cells=[c['cell_id'] for c in jobs]))
        finished=0
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks={pool.submit(client.request,c):c for c in jobs}
            for future in as_completed(tasks):
                c=tasks[future]
                try:result=future.result()
                except Exception as exc:
                    client.halt('runner_error');result='runner_error';r.write(r.PRIVATE/'runner_errors'/f'{batch}_{c["cell_id"]}.json',dict(type=type(exc).__name__,message=r.engine.redact_secret(str(exc),key),cell_id=c['cell_id']))
                if result in TERMINAL:
                    counts[c['config']][initial[c['cell_id']]]-=1;counts[c['config']][result]+=1
                finished+=1
                with client.lock:b=client.budget_snapshot()
                cp=dict(stage='amended',batch=batch,drained=finished,planned=len(jobs),counts={k:dict(+v) for k,v in counts.items()},stop_reason=client.reason,budget=b)
                r.write(r.PRIVATE/'checkpoint.json',cp,replace=True)
                print(json.dumps(dict(cell_id=c['cell_id'],status=result,terminal=sum(v[s] for v in counts.values() for s in TERMINAL),of=730,known=b['known_settled_cny'],unknown=b['completed_uncertain_reserve_cny'],inflight=b['inflight_attempts'])),flush=True)
        exact=status(cells);b=client.budget_snapshot();final=dict(stage='amended',counts=exact,stop_reason=client.reason,budget=b,at=r.engine.now())
        r.write(r.PRIVATE/'checkpoint.json',final,replace=True);r.write(r.PRIVATE/'batches'/f'amended_{batch}_result.json',final);r.public_export()
        i.save(A/'checkpoints'/f'{batch}.json',final)
        return 2 if client.reason else 0


def close(cells):
    verify_scope(cells);require(not pending(cells) and len(cells)==730,'Incomplete amended run; scoring forbidden')
    dirs=('attempt_starts','attempts','responses');files=[p for d in dirs for p in (r.PRIVATE/d).glob('*.json')]
    require(len(list((r.PRIVATE/'responses').glob('*.json')))==730,'Missing or unexpected response')
    rec=dict(reason='all_730_amended_cells_terminal',freeze_sha256=i.sha(A/'freeze.json'),scope=status(cells),records={str(p.relative_to(i.ROOT)):i.sha(p) for p in sorted(files)})
    i.save(P/'RUN_CLOSED.json',rec)


def log_tests():
    path=A/'events'/('pytest_'+w.stamp()+'.log');path.parent.mkdir(exist_ok=True,parents=True)
    with path.open('xb') as stream:
        subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',
                       'test_vsi_reason_pilot_v1.py','test_vsi_reason_pilot_v1_usage.py','test_vsi_reason_pilot_v1_amended.py'],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,check=True)
    return path


def update_doc(path,body):
    tmp=path.with_name(path.name+'.'+w.stamp()+'.tmp');tmp.write_text(body);os.replace(tmp,path)


def stopped(cells,why):
    snapshot=status(cells);b=i.read(r.PRIVATE/'budget_ledger.json');lim=i.read(r.PRIVATE/'budget_stop.json') if (r.PRIVATE/'budget_stop.json').exists() else None
    n=sum(v.get(s,0) for v in snapshot.values() for s in TERMINAL)
    receipt=dict(at=r.engine.now(),status=why,counts=snapshot,terminal=n,amended_total=730,budget=b,refused_request=lim,reference_values_read=False,scored=False)
    i.save(A/'events'/('stop_'+w.stamp()+'.json'),receipt)
    msg=['# vsi_reason_pilot_v1：修订后停止','',f'停止原因：`{why}`。已终结 {n}/730 格（包括既有 80 格）；未打开参考答案，未计算 MRA、配对差或每分成本。','','| 条件 | 已终结 | 计划 |','|---|---:|---:|']
    for c,v in snapshot.items():msg.append(f'| {"TH+L" if c=="THL" else c} | {sum(v.get(s,0) for s in TERMINAL)} | {100 if c in THINK else 265} |')
    msg+=['',f'共 {b["attempts_started"]} 次尝试；已知用量估价 ¥{b["known_settled_cny"]:.6f}，已落盘未知预留 ¥{b["completed_uncertain_reserve_cny"]:.6f}，总占用 ¥{b["budget_exposure_cny"]:.6f}/¥40；在途 {b["inflight_attempts"]}。']
    if why=='budget_stopped' and lim:msg.append(f'下一次尝试需要预留 ¥{lim["next_reservation_cny"]:.6f}，合计 ¥{lim["budget_exposure_cny"]+lim["next_reservation_cny"]:.6f}；未派发。')
    msg+=['','100 题名单与费用修订均在本次派发前冻结。两项历史对照没有重跑；旧试跑与错误记录完整保留。','']
    update_doc(P/'README.md','\n'.join(msg));i.text(A/('PAUSE_NOTE_'+w.stamp()+'.md'),'\n'.join(msg))
    return receipt


def run():
    with (P/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plan,cells,f=verified(True,True)
        if (A/'completion.json').exists(): print('Existing amended terminal receipt; no dispatch.',flush=True);return 0
        while pending(cells):
            n_before=len(pending(cells));log=A/'events'/('batch_'+w.stamp()+'.log');log.parent.mkdir(exist_ok=True,parents=True)
            with log.open('xb') as stream:
                child=subprocess.Popen([sys.executable,'-u','-B',str(Path(__file__).resolve()),'worker'],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
                def forward(signum,frame):
                    if child.poll() is None:child.send_signal(signal.SIGTERM)
                old_handlers={s:signal.signal(s,forward) for s in (signal.SIGTERM,signal.SIGINT)}
                try: rc=child.wait()
                finally:
                    for s,h in old_handlers.items():signal.signal(s,h)
            print('Batch exit',rc,'log',log.name,'pending',len(pending(cells)),flush=True)
            if rc:
                r.public_export();why=i.read(r.PRIVATE/'checkpoint.json').get('stop_reason') or ('worker_exit_'+str(rc));receipt=stopped(cells,why);log_tests()
                i.save(A/'completion.json',receipt);w.publish('Record amended reasoning budget or safety stop without scoring');return rc
            require(len(pending(cells))<n_before,'Checkpoint made no progress')
            w.publish('Checkpoint amended reasoning and uniform-frame development run')
        close(cells)
        from vsi_reason_pilot_v1_amended_analysis import analyze
        analyze();log_tests();i.save(A/'completion.json',dict(status='complete',at=r.engine.now(),total=730,scored=True,scope=status(cells),all_tests_passed=True))
        w.publish('Score amended 100-question reasoning and 265-question uniform-frame comparisons');return 0


def start():
    with (P/'.start.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (A/'completion.json').exists():raise ValueError('Amended terminal receipt already exists')
        wlock=(P/'.workflow.lock').open('a+');fcntl.flock(wlock,fcntl.LOCK_EX|fcntl.LOCK_NB);wlock.close()
        pidfile=P/'run.pid'
        if pidfile.exists():
            pid=int(pidfile.read_text());ps=subprocess.run(['ps','-p',str(pid),'-o','args='],capture_output=True,text=True)
            require('vsi_reason_pilot_v1' not in ps.stdout,'An experiment process is already active')
        log=P/('workflow_amended_'+w.stamp()+'.log')
        with log.open('xb') as stream:
            child=subprocess.Popen(['/usr/bin/nohup','/usr/bin/caffeinate','-dimsu',sys.executable,'-u','-B',str(Path(__file__).resolve()),'run'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        pidfile.write_text(str(child.pid)+'\n');i.save(A/'events'/('launch_'+w.stamp()+'.json'),dict(at=r.engine.now(),pid=child.pid,log=str(log),workers=4,budget_cny=40));print(child.pid,log,flush=True)


if __name__=='__main__':
    act=sys.argv[1]
    if act=='freeze':freeze()
    elif act=='validate':verified(True);print('Frozen amended roster and sources verified')
    elif act=='start':start()
    elif act=='run':raise SystemExit(run())
    elif act=='worker':raise SystemExit(worker())
    else:raise ValueError('Unknown action')
