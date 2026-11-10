"""Independent scan-ID metric confirmation: frozen tools, uniform raw video frames."""
import argparse
from collections import Counter
import hashlib
import importlib.util
from pathlib import Path
import random
import re
import shutil
import zipfile

import metric_tool_check_v2 as metric
import objlist_v1 as objects
import vsi_metric_confirm_v1_inputs as prior
import vsi_v2_inputs as v2
import vsi_v2_download as download
from vsi_objlist_v1_inputs import save, text, reject_references

ROOT=prior.ROOT
OUT=ROOT/'results/vsi_metric_confirm_v2'
LOCAL=OUT/'local_data'
BUDGET=12
MODELS=prior.MODELS
GEN=prior.GEN
PRICES=prior.PRICES
TASKS=prior.TASKS
HINT=prior.HINT
add_hint=prior.add_hint
read,sha,canonical_sha=prior.read,prior.sha,prior.canonical_sha
REF=prior.REF
verify_hashes=prior.verify_hashes
REV='3a6a1cf9ac54c403509b15260897cc6ddc41b408'


def method_freeze():
    old=read(prior.OUT/'freeze.json')
    original=read(metric.OUT/'freeze.json')
    paths=[ROOT/n for n in ('metric_tool_check_v2.py','metric_tool_check_v1.py','spatial_scoring.py','run.py','vsi_v1_scoring.py')]
    paths += [metric.OUT/n for n in ('PLAN.md','PLAN.sha256','SOURCE_REVIEW_NOTE.md')]
    sources={str(p):old['sources'][str(p)] for p in paths}
    for path,expected in sources.items():
        if original['sources'][path]!=expected:raise ValueError('Prior method freeze disagreement')
    sources[str(objects.ATTRS)]=old['sources'][str(objects.ATTRS)]
    sources[str(ROOT/'objlist_v1.py')]=old['sources'][str(ROOT/'objlist_v1.py')]
    sources[str(ROOT/'vsi_metric_confirm_v1_inputs.py')]=old['sources'][str(ROOT/'vsi_metric_confirm_v1_inputs.py')]
    verify_hashes(sources)
    if canonical_sha(metric.SYNONYMS)!=old['synonyms_sha256']:raise ValueError('Synonyms changed')
    path=OUT/'method_freeze.json'
    if not path.exists():save(path,dict(at=metric.now(),sources=sources,synonyms=metric.SYNONYMS,
        synonyms_sha256=canonical_sha(metric.SYNONYMS),prior_freeze_sha256=sha(prior.OUT/'freeze.json'),
        reference_values_read_this_experiment=False))
    if read(path)['sources']!=sources:raise ValueError('Frozen method would change')
    return read(path)


def select_and_build():
    method_freeze()
    import pyarrow.parquet as pq
    import torch
    old=ROOT/'results/vsi_v1'
    scene_ids=sorted(re.findall(r'^\| (scene\d{4}_\d{2}) \|',(old/'FEASIBILITY.md').read_text(),re.M))
    if len(scene_ids)!=40 or len(set(scene_ids))!=40:raise ValueError('Expected exactly40 excluded scans')
    expected=read(old/'source_manifest.json')['files']
    original_selection=read(old/'selection.json')
    if sha(REF)!=original_selection['source_parquet_sha256']:raise ValueError('Pinned debiased annotation changed')
    attrs=torch.load(objects.ATTRS,weights_only=True,map_location='cpu')
    missing=[s for s in scene_ids if s not in attrs]
    if missing:raise ValueError('Exact Mask3D scan IDs missing: '+str(missing))
    # Never project ground_truth. Full scan IDs, including suffix, are matched literally.
    columns=['id','dataset','scene_name','question_type','question','options']
    rows=pq.read_table(REF,columns=columns,filters=[('dataset','==','scannet'),('scene_name','in',scene_ids),('question_type','in',list(TASKS))]).to_pylist()
    rows=sorted(rows,key=lambda q:(q['scene_name'],q['id']));reject_references(rows)
    if len({q['id'] for q in rows})!=len(rows):raise ValueError('Duplicate question IDs')
    previous_ids={q['id'] for sp in original_selection['splits'].values() for q in sp}
    dev=read(v2.LOCAL/'questions.json')['test'];reject_references(dev)
    if {q['id'] for q in rows}&(previous_ids|{q['id'] for q in dev}):raise ValueError('Prior question overlap')
    previous_scenes={q['scene_id'] for sp in original_selection['splits'].values() for q in sp}
    if set(scene_ids)&previous_scenes:raise ValueError('Prior scan overlap')
    room_overlap=sorted({s.rsplit('_',1)[0] for s in scene_ids}&{s.rsplit('_',1)[0] for s in previous_scenes})
    save(LOCAL/'scene_only.json',[dict(scene_id=s) for s in scene_ids])
    spec=importlib.util.spec_from_file_location('_metric_confirm_v2_list_builder',ROOT/'objlist_v1.py')
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    builder.DEV_SET=builder.TEST_SET=LOCAL/'scene_only.json';builder.OUT=LOCAL/'list_build';builder.LISTS=builder.OUT/'object_lists.json'
    if not (OUT/'object_lists.json').exists():builder.build();save(OUT/'object_lists.json',read(builder.LISTS))
    lists=read(OUT/'object_lists.json')
    if set(lists['lists'])!=set(scene_ids) or lists['source_sha256']!=sha(objects.ATTRS):raise ValueError('Object list provenance mismatch')
    tools=[metric.tool_answer(q,lists['lists'][q['scene_name']]) for q in rows]
    save(OUT/'tool_answers.json',tools);text(OUT/'tool_answers.sha256',sha(OUT/'tool_answers.json')+'  tool_answers.json\n')
    devlists=read(ROOT/'results/vsi_objlist_v1/object_lists.json')['lists']
    devtools={q['id']:metric.tool_answer(q,devlists[q['scene_name']]) for q in dev if q['question_type'] in TASKS}
    rng=random.Random(0);pilot=[]
    for task,n in zip(TASKS,(3,2),strict=True):
        pool=sorted([q for q in dev if q['question_type']==task and devtools[q['id']]['estimates']['V_unique']['covered']],key=lambda q:q['id'])
        pilot+=rng.sample(pool,n)
    save(OUT/'pilot_tool_answers.json',[devtools[q['id']] for q in pilot]);save(LOCAL/'questions.json',dict(pilot=pilot,test=rows))
    counts=Counter(q['question_type'] for q in rows)
    records=[]
    for scene in scene_ids:
        c=Counter(q['question_type'] for q in rows if q['scene_name']==scene)
        records.append(dict(scene_id=scene,mask3d_exact_id=True,objects=len(lists['lists'][scene]),tasks=dict(c),questions=sum(c.values())))
    save(OUT/'selection.json',dict(revision=REV,configuration='debiased',parquet_sha256=sha(REF),
        answer_free_questions_sha256=sha(LOCAL/'questions.json'),excluded_scene_ids=scene_ids,scene_counts=records,
        splits={sp:[dict(id=q['id'],scene_id=q['scene_name'],question_type=q['question_type'],prompt_sha256=hashlib.sha256(v2.prompt(q).encode()).hexdigest()) for q in qs] for sp,qs in {'pilot':pilot,'test':rows}.items()},
        tasks=dict(counts),selected_questions=len(rows),selected_scenes=len({q['scene_name'] for q in rows}),physical_room_prefix_overlap_with_vsi_v1=room_overlap))
    coverage={t:{v:sum(q['question_type']==t and q['estimates'][v]['covered'] for q in tools) for v in metric.VERSIONS} for t in TASKS}
    save(OUT/'preflight.json',dict(questions=len(rows),source_scenes=40,selected_scenes=len({q['scene_name'] for q in rows}),mask3d_exact_matches=40,
        tasks=dict(counts),coverage=coverage,baseline_requests=2*len(rows),hint_requests=2*sum(c['V_unique'] for c in coverage.values()),pilot_requests=10,reference_values_read=False))
    lines=['# vsi_metric_confirm_v2 选题','',f'官方debiased版本 `{REV}`，仅ScanNet；只按完整扫描ID匹配，没有用_00替代_01/_02/_04。',
      f'原FEASIBILITY排除的40个扫描均在Mask3D预测属性中。本次两题型共{len(rows)}题，实际涉及{len({q["scene_name"] for q in rows})}个扫描；距离{counts[TASKS[0]]}题，面积{counts[TASKS[1]]}题。40个场景均构建清单，无目标题的场景如有则不产生模型请求。',
      f'和vsi_v1/vsi_v2题目ID不重叠；和vsi_v1完整扫描ID不重叠，去掉扫描后缀后的房间前缀重叠为：{room_overlap}。',
      '开发试跑从570题里按ID排序，random.Random(0)依次抽3道已覆盖距离题和2道已覆盖面积题；每模型5次提示请求，不按得分选题。',
      '当前只读取id/dataset/scene_name/question_type/question/options六列；没有读取ground_truth。工具代码、同义词与v1 freeze一致。','',
      '| 完整扫描ID | Mask3D | 距离题 | 面积题 | 清单物体数 |','|---|---|---:|---:|---:|']
    for c in records:lines.append(f'| {c["scene_id"]} | 是 | {c["tasks"].get(TASKS[0],0)} | {c["tasks"].get(TASKS[1],0)} | {c["objects"]} |')
    lines+=['','## 历史访问披露','',
      '旧vsi_v1_analysis.reference_rows与vsi_v2_analysis.reference_rows将整份debiased的ground_truth列载入内存，之后仅按旧入选ID计算分数。因此这40个扫描未参加旧VSI推理/评分，但不能声称它们的参考列从未被载入。这里只检查旧源码，没有读取这些参考值。新方法直接冻结旧开发方法，没有使用这些值选择规则；本次等全部调用封存后才读取新题参考。',
      '原文件不修改；预注册将保留此数据接触限制。原metric_tool_check_v2论文检索的公开示例接触情况也继续披露。']
    text(OUT/'SELECTION.md','\n'.join(lines)+'\n')
    print(read(OUT/'preflight.json'))


def frames():
    import cv2
    import numpy as np
    from PIL import Image,ImageDraw
    from vsi_v2_frames import video_frame,prepare_api_image
    selection=read(OUT/'selection.json');archive=v2.LOCAL/'scannet.zip'
    if archive.stat().st_size!=download.FILES['scannet.zip'][0] or download.sha(archive)!=download.FILES['scannet.zip'][1]:raise ValueError('Video archive hash mismatch')
    videos={};scenes={};images={}
    with zipfile.ZipFile(archive) as z:
        zip_entries=z.infolist()
        for scene in selection['excluded_scene_ids']:
            matches=[x for x in zip_entries if Path(x.filename).stem==scene and Path(x.filename).suffix.lower() in ('.mp4','.avi','.mov')]
            if len(matches)!=1:raise ValueError('Exact video missing/ambiguous: '+scene)
            info=matches[0];target=LOCAL/'videos'/(scene+Path(info.filename).suffix.lower());receipt=LOCAL/'video_receipts'/f'{scene}.json'
            if receipt.exists():
                meta=read(receipt);verify_hashes({str(target):meta['sha256']})
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                if target.exists():raise ValueError('Unreceipted video; preserve and stop')
                with z.open(info) as src,target.open('xb') as dst:shutil.copyfileobj(src,dst,8*1024*1024)
                cap=cv2.VideoCapture(str(target))
                if not cap.isOpened():raise ValueError('Video decode failed')
                meta=dict(scene_id=scene,path=str(target),sha256=download.sha(target),archive_member=info.filename,crc32=info.CRC,
                          frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),fps=cap.get(cv2.CAP_PROP_FPS),width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
                cap.release();save(receipt,meta)
            if meta['frames']<32 or meta['fps']<=0:raise ValueError('Invalid video length/FPS')
            indices=np.rint(np.linspace(0,meta['frames']-1,32)).astype(int).tolist()
            frame_receipt=LOCAL/'frame_receipts'/f'{scene}.json'
            if frame_receipt.exists():
                record=read(frame_receipt)
                if record['indices']!=indices:raise ValueError('Uniform indices changed')
                verify_hashes({r['path']:r['sha256'] for r in record['frames']})
            else:
                cap=cv2.VideoCapture(str(target));entries=[]
                for k in indices:
                    rgb=video_frame(cap,k,meta['frames'])
                    record=prepare_api_image(rgb,LOCAL/'frames'/scene/f'{k:06d}.jpg')
                    entries.append(dict(record,index=k))
                cap.release();record=dict(indices=indices,frames=entries);save(frame_receipt,record)
            videos[scene]=meta;scenes[scene]=dict(R_U32=[r['path'] for r in record['frames']],video_indices=indices)
            images.update({r['path']:r['sha256'] for r in record['frames']})
            print('frames',scene,32,flush=True)
    old_path=v2.OUT/'input_manifest.json'
    verify_hashes({str(old_path):read(prior.OUT/'freeze.json')['sources'][str(old_path)]})
    old=read(old_path)
    for q in read(LOCAL/'questions.json')['pilot']:
        scene=q['scene_name'];paths=v2.images_for(old['scenes'][scene],'R_U32')
        scenes[scene]=dict(R_U32=paths,source='unchanged vsi_v2 R_U32 for development pilot')
        images.update({p:old['images'][p] for p in paths})
    verify_hashes(images)
    save(OUT/'video_manifest.json',dict(archive_path=str(archive),archive_sha256=download.FILES['scannet.zip'][1],revision=REV,videos=videos))
    save(OUT/'input_manifest.json',dict(scenes=scenes,images=images,processing='Same vsi_v2.prepare_api_image: RGB PIL NEAREST max512 JPEG95; np.rint(linspace(0,N-1,32)); chronological; no BEV'))
    all_frames=[(s,p) for s in selection['excluded_scene_ids'] for p in scenes[s]['R_U32']]
    sample=random.Random(0).sample(all_frames,6)
    sheet=Image.new('RGB',(3*512,2*414),'white');draw=ImageDraw.Draw(sheet)
    for n,(scene,path) in enumerate(sample):
        im=Image.open(path).convert('RGB');x=(n%3)*512;y=(n//3)*414
        sheet.paste(im,(x,y));draw.text((x+8,y+388),scene+' / '+Path(path).name,fill='black')
    destination=OUT/'frame_contact_sheet.jpg'
    if destination.exists():raise ValueError('Contact sheet already exists; preserve')
    sheet.save(destination,quality=95)
    save(OUT/'frame_qa.json',dict(frames=1280,scenes=40,decoded=True,sample=[dict(scene_id=s,path=p,sha256=images[p]) for s,p in sample],contact_sheet_sha256=sha(destination),selection_seed=0))


def make_cell(q,phase,model,arm,manifest,tools):
    entry=dict(R_G32=manifest['scenes'][q['scene_name']]['R_U32'])
    adapted=dict(scenes={q['scene_name']:entry},images=manifest['images'])
    return prior.make_cell(q,phase,model,arm,adapted,tools)


def freeze():
    from vsi_v2_runtime import config
    method_freeze();endpoint,_=config();questions=read(LOCAL/'questions.json');reject_references(questions)
    manifest=read(OUT/'input_manifest.json');tools={r['qid']:r for r in read(OUT/'tool_answers.json')};pt={r['qid']:r for r in read(OUT/'pilot_tool_answers.json')}
    plans={}
    for phase in ('pilot','baseline','hint','test'):
        cells=[]
        for q in questions['pilot' if phase=='pilot' else 'test']:
            arms=('H',) if phase in ('pilot','hint') else ('R',) if phase=='baseline' else ('R','H')
            for arm in arms:
                if arm=='H' and phase!='pilot' and not tools[q['id']]['estimates']['V_unique']['covered']:continue
                target=phase if phase!='test' else 'baseline' if arm=='R' else 'hint'
                cells.extend(make_cell(q,target,m,arm,manifest,pt if phase=='pilot' else tools) for m in MODELS)
        plans[phase]=cells
    files=list(ROOT.glob('vsi_metric_confirm_v2*.py'))+list(ROOT.glob('test_vsi_metric_confirm_v2*.py'))
    files += [ROOT/n for n in ('vsi_metric_confirm_v1_inputs.py','vsi_metric_confirm_v1_runtime.py','vsi_metric_confirm_v1_workflow.py','vsi_metric_confirm_v1_analysis.py',
       'vsi_v2_inputs.py','vsi_v1_inputs.py','vsi_v1_feasibility.py','vsi_v2_prepare.py','vsi_v2_frames.py','vsi_v2_download.py','vsi_v3_inputs.py',
       'vsi_v1_runtime.py','vsi_v1_analysis.py','analysis_v2_experiment.py','vsi_v2_runtime.py','vsi_objlist_v1_inputs.py')]
    files += [OUT/n for n in ('PREREGISTRATION.md','PREREGISTRATION.sha256','method_freeze.json','object_lists.json','tool_answers.json','tool_answers.sha256',
       'pilot_tool_answers.json','selection.json','SELECTION.md','preflight.json','video_manifest.json','input_manifest.json','frame_qa.json','frame_qa.md','frame_contact_sheet.jpg')]
    files += [LOCAL/'questions.json',v2.OUT/'input_manifest.json',prior.OUT/'paired_scores.json',prior.OUT/'scores.json',prior.OUT/'freeze.json',prior.OUT/'PREREGISTRATION.md']
    sources=dict(read(OUT/'method_freeze.json')['sources']);sources.update({str(p):sha(p) for p in files})
    save(OUT/'analysis_manifest.json',dict(reference_path=str(REF),reference_sha256=read(OUT/'selection.json')['parquet_sha256'],
       access='Only exact new test IDs after RUN_CLOSED and all formal cells terminal',prior_scores_sha256=sha(prior.OUT/'paired_scores.json')))
    sources[str(OUT/'analysis_manifest.json')]=sha(OUT/'analysis_manifest.json')
    f=OUT/'freeze.json'
    if not f.exists():save(f,dict(at=metric.now(),sources=sources,images=manifest['images'],synonyms=metric.SYNONYMS,synonyms_sha256=canonical_sha(metric.SYNONYMS),
        tool_answers_sha256=sha(OUT/'tool_answers.json'),reference_values_read_this_experiment=False,budget_cny=BUDGET,prices=PRICES,formal=len(plans['test']),pilot=10))
    if read(f)['sources']!=sources:raise ValueError('Frozen sources would change')
    sources=dict(sources,**{str(f):sha(f)})
    for phase,cells in plans.items():
        payload=dict(phase=phase,endpoint=endpoint,sources=sources,images=manifest['images'],cells=cells,question_count=len({c['qid'] for c in cells}),budget_cny=BUDGET,prices=PRICES)
        private=LOCAL/f'{phase}_request_plan.json';save(private,payload);public=OUT/f'{phase}_request_plan.json'
        save(public,dict(payload,cells=[{k:v for k,v in c.items() if k!='prompt'} for c in cells],private_plan=str(private),private_plan_sha256=sha(private)))
        save(public.with_suffix('.sha256.json'),dict(sha256=sha(public)))
    text(OUT/'freeze.sha256',sha(f)+'  freeze.json\n');print({p:len(c) for p,c in plans.items()})


def load_plan(phase,verify_images=True):
    if phase not in ('pilot','baseline','hint','test'):raise ValueError('Unknown phase')
    public=OUT/f'{phase}_request_plan.json';verify_hashes({str(public):read(public.with_suffix('.sha256.json'))['sha256']})
    pub=read(public);verify_hashes({pub['private_plan']:pub['private_plan_sha256']});plan=read(pub['private_plan']);verify_hashes(plan['sources'])
    if verify_images:verify_hashes(plan['images'])
    for c in plan['cells']:
        if canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'})!=c['cell_sha256']:raise ValueError('Cell hash changed')
    return plan


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('select','frames','freeze','validate'));a=p.parse_args()
    if a.action=='select':select_and_build()
    elif a.action=='frames':frames()
    elif a.action=='freeze':freeze()
    else:
        for phase in ('pilot','baseline','hint','test'):print(phase,len(load_plan(phase)['cells']))
