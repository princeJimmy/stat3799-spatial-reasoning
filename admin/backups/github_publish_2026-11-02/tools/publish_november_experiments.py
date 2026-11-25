#!/usr/bin/env python3
"""Copy November studies into a separate checkout, never change the source workspace."""
import argparse,hashlib,json,os,re,shutil
from pathlib import Path

TEXT_EXT={'.py','.md','.txt','.json','.jsonl','.csv','.tsv','.sha256','.log','.ndjson','.yaml','.yml'}
SKIP_DIRS={'deps','assets','inputs','asset_logs','metadata','__pycache__','.git','images'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser();ap.add_argument('source',type=Path);ap.add_argument('checkout',type=Path);args=ap.parse_args();source=args.source.resolve();checkout=args.checkout.resolve();target=checkout/'work/gpt4scene_smoke'
 assert source!=target and (checkout/'.git').is_dir()
 chosen={};excluded=[]
 for p in source.glob('*.py'):chosen[p.relative_to(source).as_posix()]=p
 for name in ['.env.example','.env.mainland.example']:chosen[name]=source/name
 for top in ['analysis','results/baseline_v1','results/improve_v1']:
  for root,dirs,files in os.walk(source/top,followlinks=False):
   root=Path(root)
   for d in list(dirs):
    if d in SKIP_DIRS or (root/d).is_symlink():
     excluded.append(dict(path=(root/d).relative_to(source).as_posix(),reason='rebuildable image/dependency/download directory or absolute symlink'));dirs.remove(d)
   for name in files:
    p=root/name;rel=p.relative_to(source).as_posix()
    if p.is_symlink() or name=='execution_checkpoint.json':excluded.append(dict(path=rel,reason='machine/session-only state or symlink'));continue
    if p.suffix in TEXT_EXT or name=='paper_closed_source_prompts.png':chosen[rel]=p
    else:excluded.append(dict(path=rel,reason='non-text input/media, not part of November evidence export'))
 extra=source/'results/improve_v1/metadata/train_source.json'
 if extra.exists():chosen[extra.relative_to(source).as_posix()]=extra
 secrets=[]
 for p in source.glob('.env*'):
  if p.name.endswith('.example'):continue
  for line in p.read_text().splitlines():
   key,sep,value=line.strip().partition('=')
   if sep and re.search(r'(KEY|TOKEN|SECRET|PASSWORD)$',key) and len(value.strip().strip('\"\''))>=8:secrets.append(value.strip().strip('\"\'').encode())
 patterns=[re.compile(rb'gh[pousr]_[A-Za-z0-9]{20,}'),re.compile(rb'sk-[A-Za-z0-9_-]{20,}'),re.compile(rb'AKIA[0-9A-Z]{16}'),re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')]
 blocked=[];manifest=[]
 for rel,p in sorted(chosen.items()):
  data=p.read_bytes()
  if p.suffix in TEXT_EXT or p.name.startswith('.env'):
   if any(secret in data for secret in secrets) or any(pat.search(data) for pat in patterns):blocked.append(rel);continue
  assert len(data)<50*1024*1024,rel
  dest=target/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
  assert sha(dest)==sha(p)
  manifest.append(dict(path='work/gpt4scene_smoke/'+rel,bytes=len(data),sha256=sha(p)))
 if blocked:raise RuntimeError('Credential-like content; not publishing these files: '+json.dumps(blocked))
 report=dict(source_scope='work/gpt4scene_smoke source code, audit, baseline_v1 and improve_v1 evidence; source files copied byte-for-byte',files=manifest,file_count=len(manifest),total_bytes=sum(x['bytes'] for x in manifest),excluded=excluded,excluded_directories=sorted(SKIP_DIRS),credentials_checked=len(secrets),credential_values_never_written=True,secret_scan_passed=True,original_workspace_modified=False,notes='Prior October backup is retained. Source image bytes, downloaded full datasets, package trees and session checkpoint are omitted. Original evidence retains local absolute paths and original provenance hashes.')
 (checkout/'NOVEMBER_2026_MANIFEST.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({k:report[k] for k in ['file_count','total_bytes','credentials_checked','secret_scan_passed']},ensure_ascii=False))
if __name__=='__main__':main()
