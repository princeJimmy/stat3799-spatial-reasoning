"""Explicit post-pause entrypoint: immutable original experiment, amended ¥30 cap.

No automatic restart. `start --resume-interrupted` is an explicit future action.
Only the four recorded unknown attempts can receive local interruption observations;
they retain their original attempt numbers and uncertain billing reservations.
"""
import argparse
from contextlib import nullcontext
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import vsi_v2_inputs as i
import vsi_v2_runtime as r
import vsi_v2_workflow as w

ROOT,OUT=i.ROOT,i.OUT
FROZEN=OUT/'amendment_frozen.json'
CONFIG=OUT/'run_config.json'
_configured=False


def verify(require_published=False):
    manifest=i.read(FROZEN)
    for path,digest in manifest['sources'].items():
        if i.sha(path)!=digest:raise ValueError('Amendment source/checkpoint changed: '+path)
    for path,digest in manifest['existing_immutable_records'].items():
        if i.sha(path)!=digest:raise ValueError('Existing attempt/response record changed: '+path)
    if i.read(CONFIG)['budget_cny']!=30:raise ValueError('Amended budget must be exactly ¥30')
    if require_published:
        r.require_preregistered()
        for name in ('AMENDMENT.md','run_config.json','amendment_frozen.json'):
            for revision in ('HEAD','origin/main'):
                committed=subprocess.check_output(['git','show',f'{revision}:./results/vsi_v2/{name}'],cwd=ROOT)
                if committed!=(OUT/name).read_bytes():raise ValueError('Amendment not committed and pushed')
    return manifest


def observation(row,pause_at):
    path=Path(row['attempt_start_file'])
    if i.sha(path)!=row['attempt_start_sha256']:raise ValueError('Interrupted attempt start changed')
    start=i.read(path)
    if (start['cell_id'],start['attempt'],start['cell_sha256'])!=(row['cell_id'],row['attempt'],row['cell_sha256']):raise ValueError('Interrupted identity mismatch')
    reserve=start.get('original_reserve_microcny',start['reserved_cost_microcny'])
    return dict(start,status='transport_failure',record_type='local_interruption_observation',
        local_status='interrupted_by_user_SIGTERM',remote_completion='unknown_completion',
        interrupted_at=pause_at,recorded_at=r.engine.now(),http_status=None,usage=None,raw_response=None,response_json=None,
        answer=None,reasoning_content=None,latency_seconds=None,error_type='UserRequestedInterruption',
        error_message='Local process terminated at user request; no API response observed; remote completion and billing unknown.',
        retry_allowed=start['attempt']<4,original_reserve_microcny=reserve,settled_known_microcny=0,
        uncertain_reserve_microcny=reserve,attempt_start_sha256=row['attempt_start_sha256'])


def recover_interrupted(allowed=False):
    record=i.read(OUT/'interrupted_cells.json');added=[]
    for row in record['cells']:
        started,completed=r.engine.attempt_paths(row['cell_id'],row['attempt'])
        if completed.exists():
            if i.read(completed)['cell_sha256']!=row['cell_sha256']:raise ValueError('Recovery found mismatched existing result')
            continue
        if not allowed:raise ValueError('Unknown completion requires explicit --resume-interrupted; no requests sent')
        item=observation(row,record['at'])
        r.base.raw_write(completed,item)
        added.append(dict(cell_id=row['cell_id'],attempt=row['attempt'],path=str(completed),sha256=i.sha(completed)))
    if added:
        i.save(OUT/'events'/f'interruption_recovery_{w.stamp()}.json',dict(at=r.engine.now(),records=added,
            api_calls=0,billing_reservation_released=False,original_attempt_starts_preserved=True,
            description='Local interruption observations only; not invented remote API responses. Future retry uses the next number, at most four attempts per cell.'))
    return added


def amended_readme(writer,module,result,excluded):
    """Capture the unchanged scientific report, update only its budget sentence."""
    buffer=io.StringIO()
    class Sink:
        def __truediv__(self,name):
            if name!='README.md':raise ValueError('Unexpected report target')
            return self
        def open(self,mode):
            if mode!='x':raise ValueError('Unexpected report mode')
            return nullcontext(buffer)
    with patch.object(module,'OUT',Sink()):writer(result,excluded)
    original=buffer.getvalue()
    if original.count(' / ¥25；')!=1:raise ValueError('Budget report template changed')
    rendered=original.replace(' / ¥25；',' / ¥30；')
    rendered+='\n预算依据 AMENDMENT.md 由¥25提高到¥30；原预注册、题目、条件和分析方法不变。暂停产生的4次未知完成记录及全部费用预留均保留。\n'
    with (OUT/'README.md').open('x') as stream:stream.write(rendered)
    i.save(OUT/'report_budget_amendment.json',dict(original_template_sha256=hashlib.sha256(original.encode()).hexdigest(),
        final_sha256=i.sha(OUT/'README.md'),scientific_tables_unchanged=True,budget_cny=30))


def configure():
    global _configured
    if _configured:return
    manifest=verify();limit=i.read(CONFIG)['budget_cny']
    r.engine.BUDGET_MICROCNY=limit*1_000_000
    original_client=r.Client
    class AmendedClient(original_client):
        def budget_snapshot(self):return dict(super().budget_snapshot(),budget_cny=limit)
    r.Client=AmendedClient;r.base.Client=AmendedClient
    def write(path,value,replace=False):
        if isinstance(value,dict) and 'budget_cny' in value:value=dict(value,budget_cny=limit)
        r.base.raw_write(path,value,replace=replace)
    r.write=write;r.base.write=write;r.engine.write=write
    original_load=i.load_plan
    def load_plan(stage,verify_images=True):
        verify()
        plan=original_load(stage,verify_images)
        sources=dict(plan['sources'],**manifest['sources'],**manifest['existing_immutable_records'])
        sources[str(FROZEN)]=i.sha(FROZEN)
        # Original plan bytes/cell hashes remain unchanged; additional guards only.
        return dict(plan,sources=sources)
    i.load_plan=load_plan
    import vsi_v2_analysis as analysis
    writer=analysis.write_readme
    analysis.write_readme=lambda result,excluded:amended_readme(writer,analysis,result,excluded)
    _configured=True


def chunk(stage,max_questions=50):
    verify(require_published=True);configure()
    # The frozen wrapper r.run replaces PAUSE_NOTE.md on a later stop. Avoid that
    # replacement and retain the user's existing pause note as immutable history.
    result=r.base.run(stage,max_questions)
    if result.get('stop_reason'):
        note=OUT/f'PAUSE_NOTE_resume_{w.stamp()}.md'
        with note.open('x') as stream:stream.write('# vsi_v2 再次暂停\n\n'+json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return 2 if result.get('stop_reason') else 0


def run_chunk(stage):
    path=OUT/f'{stage}_resume_{w.stamp()}.log'
    with path.open('xb') as stream:
        proc=subprocess.run([sys.executable,'-u','-B',str(Path(__file__).resolve()),'chunk','--stage',stage],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT)
    r.public_export()
    w.local_checkpoint(f'Record amended-budget VSI v2 {stage} checkpoint (exit {proc.returncode})')
    w.push_checkpoint()
    print('Resumed chunk exit',proc.returncode,path.name,flush=True)
    return proc.returncode


def workflow(allowed=False):
    with (OUT/'.resume.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        verify(require_published=True);configure()
        with r.engine.runner_lock():added=recover_interrupted(allowed)
        if added:
            r.public_export();w.local_checkpoint('Record explicitly resumed interrupted VSI v2 attempts without releasing reserves');w.push_checkpoint()
        w.run_chunk=run_chunk
        return w.main()


def start(allowed=False):
    verify(require_published=True)
    with (OUT/'.start.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pidfile=OUT/'run.pid'
        previous=None
        if pidfile.exists():
            previous=int(pidfile.read_text())
            try:os.kill(previous,0)
            except ProcessLookupError:pass
            else:raise ValueError('Recorded PID still exists; verify it instead of launching a second process')
        log=OUT/f'workflow_resume_{w.stamp()}.log'
        command=['/usr/bin/nohup','/usr/bin/caffeinate','-dimsu',sys.executable,'-u','-B',str(Path(__file__).resolve()),'workflow']
        if allowed:command.append('--resume-interrupted')
        with log.open('xb') as stream:
            proc=subprocess.Popen(command,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        pidfile.write_text(str(proc.pid)+'\n')
        i.save(OUT/'events'/f'resume_launch_{w.stamp()}.json',dict(at=r.engine.now(),pid=proc.pid,log=str(log),budget_cny=30,
            explicit_interruption_recovery=allowed,concurrency=4,previous_pid=previous))
        print(json.dumps(dict(pid=proc.pid,log=str(log),budget_cny=30)),flush=True)
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('verify','start','workflow','chunk'))
    parser.add_argument('--resume-interrupted',action='store_true');parser.add_argument('--stage',choices=('pilot','test'),default='test')
    args=parser.parse_args()
    if args.action=='verify':
        verify();configure();print(json.dumps(dict(budget_cny=r.engine.BUDGET_MICROCNY/1e6,original_plans_unchanged=True,api_calls=0)))
    elif args.action=='start':raise SystemExit(start(args.resume_interrupted))
    elif args.action=='workflow':raise SystemExit(workflow(args.resume_interrupted))
    else:raise SystemExit(chunk(args.stage))
