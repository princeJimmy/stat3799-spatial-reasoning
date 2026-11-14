"""Resume the 141 unfinished cells of the frozen experiment at a cumulative ¥50."""
from collections import Counter
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys

import vsi_reason_pilot_v1_amended as previous
import vsi_reason_pilot_v1_inputs as inputs
import vsi_reason_pilot_v1_runtime as runtime
import vsi_reason_pilot_v1_workflow as workflow

OUT = inputs.OUT
ROOT = inputs.ROOT
HERE = OUT / 'budget50'
PARENT = OUT / 'amended_run'
LIMIT = 50
check = previous.require


def retained_sources():
    """Validate every prior hash, including the exact prefix of the extended amendment."""
    previous.old_amendment()
    check(inputs.sha(PARENT/'freeze.json') == (PARENT/'freeze.sha256').read_text().split()[0], 'Previous freeze changed')
    hashes = {}
    for name, digest in inputs.read(PARENT/'freeze.json')['sources'].items():
        path = ROOT/name
        if path == OUT/'AMENDMENT.md':
            archived = HERE/'prior_stop/AMENDMENT.md'
            check(path.read_bytes().startswith(archived.read_bytes()), 'Previous amendment text changed')
            path = archived
        check(inputs.sha(path) == digest, f'Previous frozen source changed: {name}')
        hashes[str(path.relative_to(ROOT))] = digest
    return hashes


def check_history(manifest, cells):
    allowed = {row['cell_id']:row['cell_sha256'] for row in manifest['remaining']}
    check(len(allowed) == 141 and len(cells) == 730, 'Unexpected continuation roster')
    for name, digest in manifest['prior_raw_sha256'].items():
        check(inputs.sha(runtime.PRIVATE/name) == digest, f'Saved raw record changed: {name}')
    prior_cells = {Path(name).stem for name in manifest['prior_raw_sha256'] if name.startswith('responses/')}
    check(len(prior_cells) == 589 and not prior_cells.intersection(allowed), 'A terminal cell was selected for resending')
    check({c['cell_id'] for c in cells} == prior_cells.union(allowed), 'Incomplete prior coverage')
    check(all(c['cell_sha256'] == allowed[c['cell_id']] for c in cells if c['cell_id'] in allowed), 'Changed pending request')
    for claim in (runtime.PRIVATE/'attempt_starts').glob('*.json'):
        if 'attempt_starts/' + claim.name not in manifest['prior_raw_sha256']:
            row = inputs.read(claim)
            check(allowed.get(row['cell_id']) == row['cell_sha256'], 'New attempt for an unapproved or terminal cell')


def freeze():
    hashes = retained_sources()
    local_files = [OUT/'AMENDMENT.md', PARENT/'freeze.json', PARENT/'freeze.sha256', PARENT/'completion.json',
                   HERE/'remaining.json', Path(__file__).resolve(), ROOT/'test_vsi_reason_pilot_v1_budget50.py']
    local_files.extend(p for p in (HERE/'prior_stop').rglob('*') if p.is_file())
    for path in local_files:
        hashes[str(path.relative_to(ROOT))] = inputs.sha(path)
    manifest = inputs.read(HERE/'remaining.json')
    check(len(list((runtime.PRIVATE/'attempt_starts').glob('*.json'))) == 656, 'Budget freeze must precede new requests')
    inputs.save(HERE/'freeze.json', dict(sources=hashes, budget_cny=LIMIT, old_budget_cny=40,
                remaining_sha256=inputs.sha(HERE/'remaining.json'), prior_commit=manifest['prior_commit'], reference_values_read=False))
    inputs.text(HERE/'freeze.sha256', inputs.sha(HERE/'freeze.json')+'  freeze.json\n')
    verified(True)


def verified(images=False, pushed=False):
    plan = inputs.load_plan(images)
    retained_sources()
    check(inputs.sha(HERE/'freeze.json') == (HERE/'freeze.sha256').read_text().split()[0], 'Budget freeze changed')
    frozen = inputs.read(HERE/'freeze.json')
    check(frozen['budget_cny'] == LIMIT, 'Budget authorization mismatch')
    for name, digest in frozen['sources'].items():
        check(inputs.sha(ROOT/name) == digest, f'Continuation source changed: {name}')
    selection = inputs.read(OUT/'thinking_subset.json')
    check(selection == previous.subset(inputs.read(OUT/'selection.json')), 'Thinking subset differs')
    cells = previous.included(plan['cells'], set(selection['thinking_ids']))
    roster = inputs.read(PARENT/'request_cells.json')['cells']
    check([{k:c[k] for k in ('cell_id','qid','config','cell_sha256')} for c in cells] == roster, 'Original roster differs')
    check_history(inputs.read(HERE/'remaining.json'), cells)
    if pushed:
        for path in (OUT/'AMENDMENT.md', HERE/'freeze.json', HERE/'freeze.sha256', HERE/'remaining.json'):
            rel = path.relative_to(ROOT).as_posix()
            for rev in ('HEAD','origin/main'):
                blob = subprocess.check_output(['git','show',f'{rev}:./{rel}'], cwd=ROOT)
                check(blob == path.read_bytes(), 'Budget amendment or roster not committed and pushed')
    sources = dict(frozen['sources'])
    for p in (HERE/'freeze.json', HERE/'freeze.sha256'):
        sources[str(p.relative_to(ROOT))] = inputs.sha(p)
    return plan, cells, dict(frozen, sources=sources)


def worker():
    # The frozen worker takes both the admission ceiling and its plan loader from
    # its own module. Configure them in this worker process only. Its admission,
    # payloads, attempt counter, retry limits and request ordering are unchanged.
    previous.BUDGET = LIMIT
    previous.verified = verified
    return previous.worker()


def run_tests():
    path = HERE/'events'/('pytest_'+workflow.stamp()+'.log')
    path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p.name for p in ROOT.glob('test_vsi_reason_pilot_v1*.py'))
    with path.open('xb') as log:
        subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',*files], cwd=ROOT,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    return path


def score_complete(plan, cells):
    import vsi_reason_pilot_v1_amended_analysis as analysis
    previous.verify_scope(cells)
    check(not previous.pending(cells), 'Cannot score incomplete run')
    previous.close(cells)
    closure = inputs.read(OUT/'RUN_CLOSED.json')
    check(closure['freeze_sha256'] == inputs.sha(PARENT/'freeze.json'), 'Wrong design closure')
    check(all(inputs.sha(ROOT/k) == v for k,v in closure['records'].items()), 'Closed records changed')
    rows, budget = analysis.read_rows(plan, cells)
    check(budget['budget_cny'] == LIMIT and budget['budget_exposure_cny'] <= LIMIT, 'Budget not reconciled')
    cohorts = analysis.summarize(rows, set(inputs.read(OUT/'thinking_subset.json')['thinking_ids']))
    for label, counts in [('thinking100', previous.COUNTS), ('uniform265',inputs.COUNTS)]:
        groups = cohorts[label]['by_task']
        check(all(groups[t]['n'] == n for t,n in counts.items()) and groups['all']['n'] == sum(counts.values()), 'Cohort size mismatch')
    scores = dict(development_only=True, cohorts=cohorts, budget=budget, bootstrap_reps=1000, seed=0,
                  mra_raw_scale='0-1, report multiplied by 100', official_scoring_commit=analysis.scorer.OFFICIAL_COMMIT,
                  amended_freeze_sha256=inputs.sha(PARENT/'freeze.json'), budget_freeze_sha256=inputs.sha(HERE/'freeze.json'),
                  closed_run_sha256=inputs.sha(OUT/'RUN_CLOSED.json'))
    inputs.save(OUT/'paired_scores.json', rows)
    inputs.save(OUT/'scores.json', scores)
    # The frozen report has one literal budget label. The entire statistical report comes from its original function.
    body = analysis.report(scores)
    check(body.count('/¥40')==1, 'Unexpected report budget label')
    body = body.replace('/¥40', f'/¥{LIMIT}')
    check((OUT/'README.md').read_bytes() == (HERE/'prior_stop/README.md').read_bytes() or (OUT/'README.md').read_text()==body, 'Unexpected report edit')
    previous.update_doc(OUT/'README.md', body)
    names = ('README.md','scores.json','paired_scores.json','RUN_CLOSED.json','thinking_subset.json')
    inputs.save(OUT/'RESULTS.sha256.json', {name:inputs.sha(OUT/name) for name in names})


def stop_note(cells, checkpoint):
    budget = inputs.read(runtime.PRIVATE/'budget_ledger.json')
    counts = previous.status(cells)
    reason = checkpoint.get('stop_reason') or 'worker_error'
    total = sum(v.get(key,0) for v in counts.values() for key in previous.TERMINAL)
    rows = ['# vsi_reason_pilot_v1 续跑停止记录', '', f'本轮已终结 {total}/730 格，状态 `{reason}`。', '',
            '| 条件 | 成功 | 最终链路失败 | 待完成 |', '|---|---:|---:|---:|']
    for name, states in counts.items():
        target = 100 if name in previous.THINK else 265
        ok = states.get('ok',0)
        failed = states.get('transport_failure',0)
        rows.append(f'| {"TH+L" if name=="THL" else name} | {ok} | {failed} | {target-ok-failed} |')
    rows += ['',f'已知费用估价 ¥{budget["known_settled_cny"]:.6f}，未知预留 ¥{budget["completed_uncertain_reserve_cny"]:.6f}，总占用 ¥{budget["budget_exposure_cny"]:.6f}/¥{LIMIT}。共 {budget["attempts_started"]} 次尝试。']
    if reason=='budget_stopped':
        denied = inputs.read(runtime.PRIVATE/'budget_stop.json')
        check(denied['budget_cny']==LIMIT and not denied['dispatched'], 'Invalid current budget stop')
        rows.append(f'下一次预留 ¥{denied["next_reservation_cny"]:.6f}，派发后占用将达 ¥{denied["budget_exposure_cny"]+denied["next_reservation_cny"]:.6f}。')
    rows += ['','按冻结协议，所有计划格终结后评分。本次未读取参考答案，尚无配对 MRA 或每分成本。','']
    body='\n'.join(rows)
    inputs.text(HERE/('PAUSE_NOTE_'+workflow.stamp()+'.md'),body)
    previous.update_doc(OUT/'README.md',body)
    return dict(status=reason, terminal=total, planned=730, counts=counts, budget=budget, scores_computed=False)


def run():
    with (OUT/'.workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (HERE/'completion.json').exists(): return 0
        plan,cells,_ = verified(True,True)
        previous.verify_scope(cells)
        while previous.pending(cells):
            before = len(previous.pending(cells))
            batch = HERE/'events'/('batch_'+workflow.stamp()+'.log')
            batch.parent.mkdir(parents=True,exist_ok=True)
            with batch.open('xb') as log:
                child = subprocess.Popen([sys.executable,'-B','-u',__file__,'worker'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
                def drain(signum, frame):
                    if child.poll() is None: child.send_signal(signal.SIGTERM)
                handlers = {s:signal.signal(s,drain) for s in (signal.SIGINT,signal.SIGTERM)}
                try: code = child.wait()
                finally:
                    for s,handler in handlers.items(): signal.signal(s,handler)
            print(f'Batch {batch.name}, exit {code}, {len(previous.pending(cells))} pending', flush=True)
            if code:
                if code != 2: raise RuntimeError(f'Worker exited {code}; inspect {batch.name} before resuming')
                receipt = stop_note(cells,inputs.read(runtime.PRIVATE/'checkpoint.json'))
                receipt['pytest_log']=str(run_tests().relative_to(OUT))
                inputs.save(HERE/'completion.json',receipt)
                workflow.publish('Preserve reasoning experiment checkpoint at authorized budget or safety stop')
                return code
            check(len(previous.pending(cells)) < before,'No progress in successful batch')
            workflow.publish('Checkpoint remaining reasoning and uniform-frame cells at CNY 50 budget')
        plan,cells,_ = verified(False)
        score_complete(plan,cells)
        tests = run_tests()
        inputs.save(HERE/'completion.json',dict(at=runtime.engine.now(),status='complete',total=730,counts=previous.status(cells),
                    budget=inputs.read(runtime.PRIVATE/'budget_ledger.json'),pytest_log=str(tests.relative_to(OUT)),scores_computed=True))
        workflow.publish('Report matched thinking, list interaction, and uniform-frame MRA and cost per point')
        return 0


def start():
    with (OUT/'.start.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        check(not (HERE/'completion.json').exists(), 'This continuation has already terminated')
        with (OUT/'.workflow.lock').open('a+') as work_lock:
            fcntl.flock(work_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        pidfile=OUT/'run.pid'
        if pidfile.exists():
            args=subprocess.run(['ps','-p',pidfile.read_text().strip(),'-o','args='],capture_output=True,text=True)
            check('vsi_reason_pilot_v1' not in args.stdout, 'Experiment process already exists')
        log=OUT/f'workflow_budget50_{workflow.stamp()}.log'
        with log.open('xb') as stream:
            child=subprocess.Popen(['/usr/bin/nohup','/usr/bin/caffeinate','-dimsu',sys.executable,'-B','-u',__file__,'run'],
                         cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        pidfile.write_text(str(child.pid)+'\n')
        inputs.save(HERE/'events'/('launch_'+workflow.stamp()+'.json'),dict(at=runtime.engine.now(),pid=child.pid,log=str(log),workers=4,budget_cny=LIMIT))
        print(child.pid,log,flush=True)


if __name__=='__main__':
    command=sys.argv[1]
    if command=='freeze': freeze()
    elif command=='start': start()
    elif command=='run': raise SystemExit(run())
    elif command=='worker': raise SystemExit(worker())
    else:raise SystemExit('Use freeze, start, run or worker')
