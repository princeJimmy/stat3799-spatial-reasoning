"""Answer-free full-set selection and extraction of only the 46 old scene videos."""
from collections import Counter, defaultdict
import math
from pathlib import Path
import random
import zipfile

import cv2
import pyarrow.parquet as pq

import vsi_v1_inputs as v1
import vsi_v2_download as d

ROOT,OUT,LOCAL=d.ROOT,d.OUT,d.LOCAL
DEB=ROOT/'results/vsi_v1/local_data/nyu-visionx__VSI-Bench/test_debiased.parquet'
DEB_SHA='dd4fcb087f724652f9f178af4ff6ebf2be1eb11bf7ffba51ce2b8396329ee9e1'
read,save,sha=d.read,d.save,d.sha


def old_selection():
    old=read(ROOT/'results/vsi_v1/selection.json')
    used={r['id'] for rows in old['splits'].values() for r in rows}
    scenes=set(read(ROOT/'results/vsi_v1/input_manifest.json')['scenes'])
    if len(used)!=493 or len(scenes)!=46:raise ValueError('VSI v1 identity changed')
    return used,scenes


def choose(rows):
    rng=random.Random(1)
    rows=sorted(rows,key=lambda r:r['id'])
    if len(rows)>600:
        groups=defaultdict(list)
        for row in rows:groups[v1.f.task_group(row['question_type'])].append(row)
        quota={k:600*len(v)/len(rows) for k,v in groups.items()}
        allocation={k:math.floor(v) for k,v in quota.items()}
        for k in sorted(groups,key=lambda k:(-(quota[k]-allocation[k]),k))[:600-sum(allocation.values())]:allocation[k]+=1
        rows=[r for k in sorted(groups) for r in rng.sample(groups[k],allocation[k])]
    groups=defaultdict(list)
    for row in rows:groups[row['question_type']].append(row)
    pilot=[rng.choice(groups[k]) for k in sorted(groups)]
    if len(pilot)>10:raise ValueError('Unexpected task labels')
    used={r['id'] for r in pilot}
    pilot+=rng.sample([r for r in rows if r['id'] not in used],10-len(pilot))
    used={r['id'] for r in pilot}
    sort=lambda data:sorted(data,key=lambda r:(r['scene_name'],r['id']))
    return sort(pilot),sort([r for r in rows if r['id'] not in used])


def select():
    if sha(DEB)!=DEB_SHA or sha(LOCAL/'test_pruned.parquet')!=d.FILES['test_pruned.parquet'][1]:
        raise ValueError('Pinned annotation checksum changed')
    used,scenes=old_selection()
    columns=['id','dataset','scene_name','question_type','question','options','pruned']
    deb=pq.read_table(DEB,columns=columns).to_pylist()
    pruned=pq.read_table(LOCAL/'test_pruned.parquet',columns=columns).to_pylist()
    deb_ids={r['id'] for r in deb}
    indexed={}
    duplicates=[]
    for row in deb+pruned:
        if 'ground_truth' in row:raise ValueError('Reference entered selection')
        if row['id'] in indexed:
            if row!=indexed[row['id']]:raise ValueError('Conflicting duplicate ID')
            duplicates.append(row['id'])
        else:indexed[row['id']]=row
    eligible=[dict(r,is_debiased=r['id'] in deb_ids) for r in indexed.values()
              if r['dataset']=='scannet' and r['scene_name'] in scenes and r['id'] not in used]
    pilot,test=choose(eligible)
    for row in pilot+test:v1.prompt(row)
    save(LOCAL/'questions.json',dict(pilot=pilot,test=test))
    def metadata(row):
        return dict(id=row['id'],idx=row['id'],scene_id=row['scene_name'],question_type=row['question_type'],
                    task=v1.f.task_group(row['question_type']),is_debiased=row['is_debiased'],
                    prompt_sha256=d.hashlib.sha256(v1.prompt(row).encode()).hexdigest())
    result=dict(revision=d.REV,configuration='full = test_debiased.parquet + test_pruned.parquet',
        identity='Official id is the requested idx; never row position.',seed=1,
        old_ids_count=len(used),old_scene_pool=sorted(scenes),full_rows=len(deb)+len(pruned),unique_full_ids=len(indexed),
        duplicate_ids=duplicates,eligible_count=len(eligible),eligible=[metadata(r) for r in sorted(eligible,key=lambda r:r['id'])],
        selected_count=len(pilot)+len(test),pilot_selection='One random per available raw task label, seeded top-up to 10; seed1.',
        splits={'pilot':[metadata(r) for r in pilot],'test':[metadata(r) for r in test]},
        answer_free_questions_sha256=sha(LOCAL/'questions.json'),
        sources={str(p):sha(p) for p in [DEB,LOCAL/'test_pruned.parquet',ROOT/'results/vsi_v1/selection.json',ROOT/'results/vsi_v1/input_manifest.json']})
    save(OUT/'selection.json',result)
    counts=lambda rows:Counter(v1.f.task_group(r['question_type']) for r in rows)
    a,b,c=counts(eligible),counts(pilot),counts(test)
    missing=sorted(scenes-{r['scene_name'] for r in eligible})
    lines=['# vsi_v2 选题','',f'固定版本 {d.REV}；full共{len(indexed)}个唯一id。官方列名是id，本实验的idx是该id的别名，不使用行号。',
        f'排除vsi_v1全部493题后，原46场景池内有{len(eligible)}道新题、{len({r["scene_name"] for r in eligible})}个场景。',
        f'新题中属于debiased的题数：{sum(r["is_debiased"] for r in eligible)}；因此D4子集为空时报告不适用，不补题。',
        f'不超过600，全部纳入；按seed1留出10题试跑，正式{len(test)}题。两者互斥，均与vsi_v1全部试跑和正式题无重叠。',
        '场景和 vsi_v1 相同，只是题目不同：此处表示来自同一场景池，不是新场景重复。实际有新题的场景数单列，未人为补足46场景。',
        f'无新题场景：{", ".join(missing) or "无"}。正式题涉及{len({r["scene_name"] for r in test})}个场景。','',
        '| 任务 | 新题候选 | 试跑 | 正式 |','|---|---:|---:|---:|']
    for task in v1.f.TASKS:lines.append(f'| {task} | {a[task]} | {b[task]} | {c[task]} |')
    lines+=['','方向easy/medium/hard在上表合并。抽样只使用题目、选项、场景和任务字段，未读取ground_truth。',
        '新题均来自官方pruned子集，与vsi_v1的debiased题分布不同；同场景和题目互斥均不意味着独立的新场景验证。']
    with (OUT/'SELECTION.md').open('x') as stream:stream.write('\n'.join(lines)+'\n')
    print(dict(eligible=len(eligible),pilot=len(pilot),test=len(test),scenes=len({r['scene_name'] for r in eligible})),flush=True)
    return result


def extract_videos():
    archive=LOCAL/'scannet.zip'
    if archive.stat().st_size!=d.FILES['scannet.zip'][0] or sha(archive)!=d.FILES['scannet.zip'][1]:
        raise ValueError('Video archive checksum mismatch')
    _,scenes=old_selection()
    result={}
    with zipfile.ZipFile(archive) as z:
        candidates={scene:[info for info in z.infolist() if Path(info.filename).stem==scene and Path(info.filename).suffix.lower() in ('.mp4','.avi','.mov')]
                    for scene in sorted(scenes)}
        if any(len(v)!=1 for v in candidates.values()):raise ValueError('Expected exactly one video for each old scene')
        for scene,entries in candidates.items():
            info=entries[0]
            if info.file_size>1024**3:raise ValueError('Unexpected video size')
            target=LOCAL/'videos'/(scene+Path(info.filename).suffix.lower())
            receipt=LOCAL/'video_receipts'/f'{scene}.json'
            if target.exists():
                old=read(receipt)
                if sha(target)!=old['sha256']:raise ValueError('Existing video changed')
                result[scene]=old;continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with z.open(info) as src,target.open('xb') as dst:
                d.shutil.copyfileobj(src,dst,8*1024*1024)
            cap=cv2.VideoCapture(str(target))
            if not cap.isOpened():raise ValueError('Video cannot be decoded')
            row=dict(scene_id=scene,path=str(target),archive_member=info.filename,bytes=target.stat().st_size,
                crc32=info.CRC,sha256=sha(target),frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),fps=cap.get(cv2.CAP_PROP_FPS),
                width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
            cap.release()
            if row['frames']<32 or row['fps']<=0:raise ValueError('Invalid video metadata')
            save(receipt,row);result[scene]=row
            print('video',scene,row['frames'],row['fps'],row['width'],row['height'],flush=True)
    save(OUT/'video_manifest.json',dict(archive=read(OUT/'scannet_zip_download.json'),videos=result))
    return result


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('select','videos'))
    a=p.parse_args();select() if a.action=='select' else extract_videos()
