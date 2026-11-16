"""Launch the frozen amended workflow with the writer bound to its own private directory."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import signal
import subprocess
import sys
from unittest.mock import patch

import routed_confirm_kimi_v1_revised as r

HERE=Path(__file__).resolve()
RECEIPT=r.AM/'transport_fix.json'
NOTE=r.AM/'TRANSPORT_NOTE.md'


@contextmanager
def scoped_writer():
    isolated=r.engine.write
    r.require(isolated.__code__.co_code==r.k.transport.write.__code__.co_code and
              isolated.__globals__['OUT']==r.PRIVATE,'Wrong writer or directory binding')
    with patch.object(r.k.transport,'write',isolated):
        try:
            yield
        finally:
            r.engine.write=isolated


def freeze():
    terminal=sorted(r.AM.glob('stop_*.json'))
    r.require(not list((r.PRIVATE/'attempt_starts').glob('*.json')),'Freeze the writer fix before any new dispatch')
    files=[HERE,r.ROOT/'test_routed_confirm_kimi_v1_transport.py',NOTE,r.AM/'development_plan.json',
           *terminal,*sorted((r.AM/'runner_errors').glob('*.json'))]
    r.put(RECEIPT,dict(sources={str(p):r.sha(p) for p in files},new_http_attempts_before_fix=0,
          previous_known_cny=.447228,previous_unknown_cny=1.418756,connect_timeout=20,read_timeout=300,max_workers=2))
    r.sidecar(RECEIPT)


def verify():
    r.verify_sidecar(RECEIPT)
    sources=r.read(RECEIPT)['sources']
    r.FrozenGuard(sources).verify()
    for p in (RECEIPT,RECEIPT.with_suffix('.sha256'),HERE,NOTE):
        r.committed(p,'HEAD');r.committed(p,'origin/main')


def launch(stage):
    verify()
    r.load('formal' if stage=='formal' else 'development')
    log=r.LOCAL/(stage+'_'+r.stamp()+'.log')
    with log.open('xb') as f:
        child=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',str(HERE),'run',stage],
              stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,cwd=r.ROOT,start_new_session=True,close_fds=True)
    r.put(r.OUT/'run.pid',(str(child.pid)+'\n').encode(),mutable=True)
    print(child.pid,log,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('freeze','run','launch'))
    p.add_argument('stage',choices=('development','formal','pricing'),nargs='?',default='development')
    args=p.parse_args()
    if args.action=='freeze':freeze()
    elif args.action=='launch':launch(args.stage)
    else:
        verify()
        def halt(sig,frame):
            if r.active is not None:r.active.halt('signal_stop')
        signal.signal(signal.SIGTERM,halt);signal.signal(signal.SIGINT,halt)
        with scoped_writer():
            r.run(args.stage)
