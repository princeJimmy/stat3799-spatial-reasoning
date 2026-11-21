"""Run each smoke project pytest module with no network or writes to historical experiments."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results/gpt4o_vsi_v1'


def run():
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder=OUT/'local_data/tests'/stamp
    folder.mkdir(parents=True)
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
             PYTHONPATH=str(ROOT/'gpt4o_vsi_v1_test_support')+os.pathsep+str(ROOT))
    subprocess.run([sys.executable,'-B','-c','import sys; assert sys.gpt4o_vsi_test_guards'],cwd=ROOT,env=env,check=True)
    cases=[]
    total=Counter()
    for file in sorted(ROOT.glob('test_*.py')):
        p=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',file.name],env=env,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT,cwd=ROOT)
        (folder/(file.stem+'.log')).write_bytes(p.stdout)
        line=p.stdout.decode(errors='replace').splitlines()[-1:]
        counts={k:int(v) for v,k in re.findall(r'(\d+) (passed|failed|skipped|xfailed|xpassed|errors?)\b',' '.join(line))}
        total.update(counts)
        cases.append(dict(module=file.name,code=p.returncode,counts=counts,log_sha256=hashlib.sha256(p.stdout).hexdigest()))
        if p.returncode: print('Failed',file.name,folder,flush=True)
    passed=all(c['code']==0 and c['counts'].get('passed',0)>0 for c in cases)
    result=dict(passed=passed,counts=total,modules=cases,guard='Network, real project writes, .env and VSI annotation reads blocked')
    s=json.dumps(result,indent=2)+'\n'
    (folder/'pytest.json').write_text(s)
    (OUT/f'pytest_{stamp}.json').write_text(s)
    print(stamp,dict(total),len(cases),passed,flush=True)
    if not passed: raise SystemExit(1)


if __name__=='__main__':
    run()
