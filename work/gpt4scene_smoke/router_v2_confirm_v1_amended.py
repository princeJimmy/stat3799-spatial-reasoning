"""Apply the registered pilot and transport amendment while retaining the original ledgers."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import os
from pathlib import Path
import signal
import subprocess
import sys

import router_v2_confirm_v1_inputs as i
import router_v2_confirm_v1_runtime as original
import vsi_v1_scoring as official

OUT, PRIVATE = i.OUT, original.PRIVATE
engine, base = original.engine, original.base
AM = OUT / 'amendment'
PUBLIC = OUT / 'runtime_amended'
STOP_COMMIT = '4556cef806f46540584e0791f5ea5fb88bbdfe06'
OLD_CELL = 'pilot_q3_R_scene0653_00_3034'
SUPPLEMENT = OLD_CELL + '_amend1'
read, sha, require = i.read, i.sha, i.require


def stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')


def amended_gate(sample, estimate):
    require(len(sample) == 10 and len({c['cell_id'] for c, _, _ in sample}) == 10, 'Original ten cells required')
    answered, invalid, lost = [], [], []
    for c, r, options in sample:
        if r['status'] == 'transport_failure':
            lost.append(c['cell_id'])
            continue
        require(r['status'] == 'ok', 'Nonterminal pilot row')
        answered.append(c['cell_id'])
        if (official.parsed_answer(r.get('answer') or '', c['question_type'], options) is None
                or r.get('finish_reason') == 'length'):
            invalid.append(c['cell_id'])
    ratio = len(invalid) / len(answered) if answered else None
    return dict(passed=ratio is not None and ratio <= .05 and len(lost) <= 2 and estimate <= 5,
                received=len(answered), bad_or_truncated=len(invalid), invalid_cells=invalid, parse_failure_rate=ratio,
                terminal_transport_failures=len(lost), failed_cells=lost, original_cells=10,
                estimate_cny=estimate, price_stop_cny=5, transport_stop_above=2)


def supplemental_cell():
    matches=[c for c in i.load_plan('pilot',False)['cells'] if c['cell_id']==OLD_CELL]
    require(len(matches)==1,'Missing original pilot cell')
    c=dict(matches[0],cell_id=SUPPLEMENT)
    c.pop('cell_sha256')
    c['cell_sha256']=i.canonical_sha(c)
    return c


def verify_original_stop():
    stop=read(OUT/'PILOT_STOP.json')
    i.git_file_matches(OUT/'PILOT_STOP.json',STOP_COMMIT)
    i.verify({str(OUT/k):v for k,v in stop['public_record_sha256'].items()})
    require(stop['new_formal_attempts']==0 and not stop['holdout_targets_accessed'],'Original closure mismatch')
    return stop


def freeze():
    i.registration()
    previous=verify_original_stop()
    require(not (PRIVATE/'responses'/f'{SUPPLEMENT}.json').exists() and
            not list((PRIVATE/'attempt_starts').glob('test_*.json')), 'Freeze must precede new requests')
    old=read(OUT/'pilot_gate.json')
    plan=i.load_plan('pilot')
    qs={q['id']:q for q in read(i.LOCAL/'questions.json')['pilot']}
    sample=[(c,read(PRIVATE/'responses'/(c['cell_id']+'.json')),qs[c['qid']]['options']) for c in plan['cells']]
    gate=amended_gate(sample,old['projected_total_cny'])
    require(gate['passed'] and gate['received']==9 and gate['invalid_cells']==[] and gate['failed_cells']==[OLD_CELL],
            'Pilot differs from registered amendment')
    i.save(AM/'pilot_gate.json',gate)
    for name in ('README.md','RESULTS.sha256.json','TESTS.json'):
        i.git_file_matches(OUT/name,STOP_COMMIT)
        path=AM/'original_stop'/name
        path.parent.mkdir(parents=True,exist_ok=True)
        i.text(path,(OUT/name).read_text())
        require(sha(path)==sha(OUT/name),'Archive must be byte-identical')
    original_request=read(PRIVATE/'requests'/f'{OLD_CELL}.json')
    index={r['cell_id']:r for r in read(OUT/'runtime/request_index.json')}
    require(index[OLD_CELL]['request_body_sha256']==original_request['request_body_sha256'],'Historical request hash mismatch')
    c=supplemental_cell()
    files=[OUT/'AMENDMENT.md',OUT/'PREREGISTRATION.md',OUT/'freeze.json',OUT/'PILOT_STOP.json',
           AM/'pilot_gate.json',Path(__file__).resolve(),i.ROOT/'test_router_v2_confirm_v1_amended.py']
    obj=dict(sources={str(p):sha(p) for p in files},original_stop_commit=STOP_COMMIT,
             pilot_gate=gate,supplemental_cell_id=SUPPLEMENT,supplemental_cell_sha256=c['cell_sha256'],
             supplemental_body_sha256=original_request['request_body_sha256'],supplemental_max_attempts=1,
             formal_cells=116,workers=2,connect_timeout_seconds=20,read_timeout_seconds=180,
             formal_max_attempts=4,budget_cny=i.BUDGET,old_exposure_cny=previous['expense']['exposure_cny'],
             formal_plan_sha256=sha(OUT/'test_request_plan.json'),formal_starts=0,holdout_scores_read=False)
    i.save(AM/'freeze.json',obj)
    i.text(AM/'freeze.sha256',sha(AM/'freeze.json')+'  freeze.json\n')


def verified(published=True):
    i.registration()
    doc=read(AM/'freeze.json')
    require((AM/'freeze.sha256').read_text().split()==[sha(AM/'freeze.json'),'freeze.json'],'Amendment freeze changed')
    i.verify(doc['sources'])
    verify_original_stop()
    if published:
        for p in (OUT/'AMENDMENT.md',AM/'freeze.json',AM/'freeze.sha256',AM/'pilot_gate.json'):
            i.git_file_matches(p,'HEAD');i.git_file_matches(p,'origin/main')
    require(doc['pilot_gate']['passed'] and doc['formal_plan_sha256']==sha(OUT/'test_request_plan.json'),
            'Formal dispatch not authorized by amended freeze')
    return doc


class Client(original.Client):
    def __init__(self, endpoint, key, guard, supplemental_hash):
        super().__init__(endpoint,key,guard)
        self.limit=2
        self.supplemental_hash=supplemental_hash

    def admit(self,cell,number,request_file):
        if cell['cell_id']==SUPPLEMENT:
            require(number==1 and read(request_file)['request_body_sha256']==self.supplemental_hash,
                    'Supplemental dispatch count or bytes differ')
        return super().admit(cell,number,request_file)

    def settle(self,cell,number,record):
        super().settle(cell,number,record)
        if cell['cell_id']==SUPPLEMENT and record['status']!='ok':
            # The parent has already durably settled this attempt. Keep retry_allowed
            # as observed and prevent the transport loop from starting attempt two.
            self.halt('supplemental_attempt_settled')

    def budget_snapshot(self):
        return dict(super().budget_snapshot(),scope='Original pilot, one supplemental attempt, 116 formal cells',
                    workers_max=2,read_timeout_seconds=180)


def client_for(stage,doc):
    plan=i.load_plan(stage)
    endpoint,key=base.config()
    require(endpoint==plan['endpoint'],'Endpoint changed')
    guard=dict(plan['sources'])
    guard.update(doc['sources'])
    for p in (AM/'freeze.json',AM/'freeze.sha256',i.LOCAL/f'{stage}_request_plan.json',
              OUT/f'{stage}_request_plan.json',OUT/f'{stage}_request_plan.sha256.json'):
        guard[str(p)]=sha(p)
    return Client(endpoint,key,base.FrozenGuard(guard),doc['supplemental_body_sha256'])


def archive_public():
    """Public amendment records have their own directory; original pilot export remains verifiable."""
    def is_new(p):
        return p.name.startswith('test_') or p.name.startswith(SUPPLEMENT)
    for folder in ('attempt_starts','attempts','responses'):
        dest=PUBLIC/folder
        for p in (PRIVATE/folder).glob('*.json'):
            if not is_new(p) or (dest/p.name).exists(): continue
            row=read(p)
            if folder=='responses':
                row={k:v for k,v in row.items() if k!='prompt'}
                row['private_response_sha256']=sha(p)
            i.save(dest/p.name,row)
    for folder in ('amended_batches','runner_errors'):
        for p in (PRIVATE/folder).glob('*.json'):
            if not (PUBLIC/folder/p.name).exists():i.save(PUBLIC/folder/p.name,read(p))
    PUBLIC.mkdir(parents=True,exist_ok=True)
    for name in ('budget_ledger.json','checkpoint_amended.json','budget_stop.json','interrupted_amended.json'):
        p=PRIVATE/name
        if p.exists():atomic_bytes(PUBLIC/name,p.read_bytes())
    idx=[]
    for p in sorted((PRIVATE/'requests').glob('*.json')):
        if is_new(p):
            row=read(p)
            idx.append({k:row[k] for k in ('cell_id','cell_sha256','request_body_sha256','request_bytes','content_order','endpoint')})
    import json
    atomic_bytes(PUBLIC/'request_index.json',(json.dumps(idx,indent=2)+'\n').encode())


def atomic_bytes(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name('.'+p.name+'.'+str(os.getpid())+'.tmp')
    with tmp.open('wb') as stream:
        stream.write(data);stream.flush();os.fsync(stream.fileno())
    os.replace(tmp,p)


def supplemental(doc):
    c=supplemental_cell()
    require(c['cell_sha256']==doc['supplemental_cell_sha256'],'Supplemental cell changed')
    started,completed=engine.attempt_paths(SUPPLEMENT,1)
    dest=PRIVATE/'responses'/(SUPPLEMENT+'.json')
    client=client_for('pilot',doc)
    if dest.exists():
        require(started.exists() and completed.exists(),'Incomplete supplemental history')
    elif completed.exists():
        require(started.exists(),'Supplemental attempt without start')
        client.finish(c,read(completed),1)
    elif started.exists():
        # Remote completion is unknown. Preserve the start and its full reserve,
        # close it without issuing another HTTP request, as authorized for this pilot.
        record=dict(read(started),status='transport_failure',error_type='InterruptedUnknownCompletion',
                    http_status=None,raw_response=None,response_json=None,usage=None,retry_allowed=False)
        engine.Client.settle(client,c,1,record)
        client.finish(c,record,1)
    else:
        client.request(c)
        if completed.exists() and not dest.exists():client.finish(c,read(completed),1)
    archive_public()
    require(dest.exists() and started.exists() and completed.exists(),'Supplemental attempt not terminal')
    require(len(list((PRIVATE/'attempt_starts').glob(SUPPLEMENT+'_*.json')))==1 and
            read(PRIVATE/'requests'/(SUPPLEMENT+'.json'))['request_body_sha256']==doc['supplemental_body_sha256'],
            'Supplemental integrity mismatch')
    x=read(dest)
    i.save(AM/'supplemental.json',dict(cell_id=SUPPLEMENT,original_cell=OLD_CELL,status=x['status'],
           request_body_sha256=doc['supplemental_body_sha256'],attempt_number=1,
           error_type=read(completed).get('error_type'),http_status=x.get('http_status'),
           response_sha256=sha(dest),usage=x.get('usage'),counted_in_formal=False))
    if client.reason not in (None,'supplemental_attempt_settled'):
        raise RuntimeError('Original circuit breaker: '+client.reason)
    print('Supplement:',x['status'],'/ one attempt',flush=True)


def check_states(cells):
    unsafe=[c['cell_id'] for c in cells if engine.state(c) in ('unknown_dispatch','invalid_attempt_log','invalid_response_log')]
    if unsafe:
        engine.write(PRIVATE/'interrupted_amended.json',dict(cells=unsafe,at=engine.now()),replace=True)
        archive_public()
        raise RuntimeError('Unresolved formal dispatch. Existing reservation preserved.')


def close(cells):
    require(all(engine.state(c) in ('ok','transport_failure') for c in cells),'Formal calls not terminal')
    all_cells=i.load_plan('pilot',False)['cells']+[supplemental_cell()]+cells
    starts={p.name for p in (PRIVATE/'attempt_starts').glob('*.json')}
    ends={p.name for p in (PRIVATE/'attempts').glob('*.json')}
    require(starts==ends and {p.stem for p in (PRIVATE/'responses').glob('*.json')}=={c['cell_id'] for c in all_cells},
            'Run closure contains missing or extra records')
    ledger=read(PRIVATE/'budget_ledger.json')
    require(ledger['inflight_attempts']==0 and ledger['budget_exposure_cny']<=i.BUDGET and
            ledger['attempts_started']==len(starts),'Final ledger mismatch')
    hashes={str(p):sha(p) for sub in ('attempt_starts','attempts','responses') for p in sorted((PRIVATE/sub).glob('*.json'))}
    i.save(OUT/'RUN_CLOSED.json',dict(status=dict(Counter(engine.state(c) for c in all_cells)),
           pilot_cells=10,supplemental_cells=1,formal_status=dict(Counter(engine.state(c) for c in cells)),
           attempts=len(starts),known_cny=ledger['known_settled_cny'],unknown_cny=ledger['uncertain_reserve_cny'],
           record_hashes=hashes,amendment_sha256=sha(OUT/'AMENDMENT.md')))
    print('Closed:',dict(Counter(engine.state(c) for c in cells)),flush=True)


def run():
    with engine.runner_lock():
        doc=verified()
        if (OUT/'RUN_CLOSED.json').exists():
            i.verify(read(OUT/'RUN_CLOSED.json')['record_hashes']);return
        cells=i.load_plan('test')['cells']
        require(len(cells)==116,'Formal request count changed')
        check_states(cells)
        supplemental(doc)
        client=client_for('test',doc)
        pending=[c for c in cells if engine.state(c) not in ('ok','transport_failure')]
        start=stamp()
        engine.write(PRIVATE/'amended_batches'/(start+'_start.json'),dict(workers=2,read_timeout_seconds=180,
                     pending_cells=[c['cell_id'] for c in pending],at=engine.now()))
        counts=Counter(engine.state(c) for c in cells if engine.state(c) in ('ok','transport_failure'))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs={pool.submit(client.request,c):c for c in pending}
            for fut in as_completed(jobs):
                c=jobs[fut]
                try: state=fut.result()
                except Exception as exc:
                    client.halt('runner_error')
                    engine.write(PRIVATE/'runner_errors'/(stamp()+'_'+c['cell_id']+'.json'),
                                 dict(cell_id=c['cell_id'],type=type(exc).__name__))
                    raise
                if state in ('ok','transport_failure'):
                    counts[state]+=1
                    batch=dict(stage='test',completed=sum(counts.values()),total=116,counts=dict(counts),
                               workers=2,last_cell=c['cell_id'],state=state,stop_reason=client.reason,at=engine.now())
                    engine.write(PRIVATE/'checkpoint_amended.json',batch,replace=True)
                    print(batch,flush=True)
                    if sum(counts.values())%10==0:archive_public()
        if client.reason:
            archive_public()
            raise RuntimeError('Formal run stopped: '+client.reason)
        close(cells)
        archive_public()


def launch():
    verified()
    if (OUT/'RUN_CLOSED.json').exists():
        print('Run already closed');return
    directory=i.LOCAL/'amendment';directory.mkdir(parents=True,exist_ok=True)
    log=directory/('run_'+stamp()+'.log')
    with engine.runner_lock(),log.open('xb') as f:
        proc=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-u',str(Path(__file__).resolve()),'worker'],
                              cwd=i.ROOT,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,
                              start_new_session=True,close_fds=True)
        atomic_bytes(OUT/'run.pid',(str(proc.pid)+'\n').encode())
        i.save(directory/('launch_'+stamp()+'.json'),dict(pid=proc.pid,log=str(log),at=engine.now()))
    print('PID',proc.pid,'log',log,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('freeze','launch','worker'))
    action=parser.parse_args().action
    if action=='freeze':freeze()
    elif action=='launch':launch()
    else:
        signal.signal(signal.SIGTERM,original.transport.stop_handler)
        signal.signal(signal.SIGINT,original.transport.stop_handler)
        try:run()
        except BaseException:
            archive_public()
            raise
