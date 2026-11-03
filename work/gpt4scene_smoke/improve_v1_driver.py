#!/usr/bin/env python3
"""One-off stage coordinator; never starts the test before a frozen dev choice."""
import json,subprocess,sys,time
from pathlib import Path
from improve_v1_prepare import OUT,ROOT,read,write
import baseline_v1 as b
print('waiting for initial development batch',b.now(),flush=True)
while not (OUT/'dev_run_status.json').exists():time.sleep(5)
status=read(OUT/'dev_run_status.json');counts=status['counts']
if any(counts.get(k,0) for k in ['not_started','budget_stopped','runner_error']):
 write(OUT/'driver_status.json',dict(status='blocked_initial_batch',development_status=status,time=b.now()));raise SystemExit(2)
assert sum(counts.values())==1400
write(OUT/'driver_start.json',dict(created_at=b.now(),initial_status=status,next_stage='dev selection; optional development rounds; freeze; once-only test; offline analysis'))
print('development complete; starting pre-registered selection flow',b.now(),flush=True)
r=subprocess.run([sys.executable,'-B',str(ROOT/'improve_v1_analysis.py'),'flow'],cwd=ROOT)
write(OUT/'driver_status.json',dict(status='complete' if r.returncode==0 else 'failed',returncode=r.returncode,completed_at=b.now()))
raise SystemExit(r.returncode)
