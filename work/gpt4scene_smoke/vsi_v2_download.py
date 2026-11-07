"""Pinned public VSI downloads; resumable chunks, retained errors, no model calls."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import uuid

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT/'results/vsi_v2'
LOCAL = OUT/'local_data'
REV = '3a6a1cf9ac54c403509b15260897cc6ddc41b408'
REPO = 'nyu-visionx/VSI-Bench'
FILES = {
    'test_pruned.parquet': (89920,'b029b219535db754c49b967a1739eb878078796eae3bc8b1252ea9d55cd7f5cc'),
    'scannet.zip': (2885230719,'787b0c061bde5c1f5e076012c1239340fdb1330787c644977c7cad5cdbe1d548'),
}
CHUNK = 8*1024*1024


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    if path.exists():
        if path.read_text()!=data:raise ValueError('Refusing to replace existing artifact: '+path.name)
    else:
        with path.open('x') as stream:stream.write(data)


def range_chunk(name,index,start,end,total):
    folder=LOCAL/'downloads'/name/f'{index:04d}'
    folder.mkdir(parents=True,exist_ok=True)
    for meta in sorted(folder.glob('attempt_*.json')):
        row=read(meta)
        if row.get('status')=='ok':
            path=Path(row['path'])
            if path.stat().st_size!=end-start+1 or sha(path)!=row['sha256']:
                raise ValueError('Existing completed download chunk changed')
            return path
    for number in range(1,5):
        meta=folder/f'attempt_{number}.json'
        target=folder/f'attempt_{number}.part'
        if meta.exists() or target.exists():continue
        base='https://huggingface.co' if number<=2 else 'https://hf-mirror.com'
        url=f'{base}/datasets/{REPO}/resolve/{REV}/{name}'
        row=dict(name=name,index=index,start=start,end=end,attempt=number,source_base=base,
                 at=datetime.now(timezone.utc).isoformat(),path=str(target))
        session=requests.Session();session.trust_env=False
        try:
            with session.get(url,params={'download':'true','vsi_range':uuid.uuid4().hex},
                headers={'Range':f'bytes={start}-{end}','Accept-Encoding':'identity'},
                stream=True,timeout=(30,120)) as response:
                row['http_status']=response.status_code
                if response.status_code!=206 or response.headers.get('Content-Range')!=f'bytes {start}-{end}/{total}':
                    raise ValueError('Unexpected HTTP status or byte range')
                received=0
                with target.open('xb') as stream:
                    for data in response.iter_content(1024*1024):
                        received+=len(data)
                        if received>end-start+1:raise ValueError('Range overrun')
                        stream.write(data)
                if received!=end-start+1:raise ValueError('Truncated range')
                row.update(status='ok',bytes=received,sha256=sha(target))
                save(meta,row)
                return target
        except (requests.RequestException,ValueError,OSError) as exc:
            row.update(status='failed',error_type=type(exc).__name__,
                       bytes=target.stat().st_size if target.exists() else 0)
            save(meta,row)
            print(json.dumps(dict(file=name,chunk=index,attempt=number,status='failed',error_type=type(exc).__name__)),flush=True)
        finally:
            session.close()
    raise RuntimeError(f'Download attempts exhausted for {name} chunk {index}; all records retained')


def download(name,workers=4):
    size,expected=FILES[name]
    target=LOCAL/name
    if target.exists():
        if target.stat().st_size!=size or sha(target)!=expected:raise ValueError('Pinned download mismatch')
        return target
    jobs=[(name,j,start,min(size-1,start+CHUNK-1),size) for j,start in enumerate(range(0,size,CHUNK))]
    parts={}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(range_chunk,*job):job[1] for job in jobs}
        for future in as_completed(futures):
            parts[futures[future]]=future.result()
            if len(parts)%20==0 or len(parts)==len(jobs):
                print(json.dumps(dict(file=name,completed_chunks=len(parts),total_chunks=len(jobs))),flush=True)
    partial=LOCAL/f'{name}.assembly_{uuid.uuid4().hex}.part'
    with partial.open('xb') as stream:
        for j in sorted(parts):
            with parts[j].open('rb') as source:shutil.copyfileobj(source,stream,8*1024*1024)
    if partial.stat().st_size!=size or sha(partial)!=expected:raise ValueError('Full pinned SHA256 mismatch; assembly retained')
    partial.rename(target)
    save(OUT/f'{name.replace(".","_")}_download.json',dict(repository=REPO,revision=REV,name=name,bytes=size,
        sha256=expected,path=str(target),chunks=len(jobs),api_calls=0))
    print('Verified',name,size,expected,flush=True)
    return target


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('name',choices=tuple(FILES));p.add_argument('--workers',type=int,default=4)
    args=p.parse_args();download(args.name,args.workers)
