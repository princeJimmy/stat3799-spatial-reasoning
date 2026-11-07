"""Offline, marker-masked frame alignment. No question/reference or API access."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import random
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw

import vsi_v2_prepare as p
import marker_removal

ROOT, OUT, LOCAL = p.ROOT, p.OUT, p.LOCAL
sys.path.insert(0, str(OUT/'deps'))
from skimage.metrics import structural_similarity

read, save, sha = p.read, p.save, p.sha
PROTOCOL = dict(version=1, probe_positions=[0,16,31], identity_median_threshold=0.8,
    match_threshold=0.6, maximum_unmatched_rate=0.05, radius_frames=60, zero_based=True,
    resize_width=320, diagnostic_resampling='PIL BILINEAR', common_shape='centre crop to minimum height; no warp',
    ssim=dict(channel_axis=2, data_range=255, win_size=7, gaussian_weights=False, use_sample_covariance=True),
    exclusion='marker_removal.find_markers at original resolution; circles r+4 and cluster bounding boxes +4; NEAREST mask resize; dilate 3px; omit 3px image border',
    search='If scene probe median <0.8, search every frame at k+-60. In confirmed scenes, any individual direct score <0.6 is also searched within k+-60 before declaring unmatched.',
    tie_break='highest SSIM, then closest to original k, then earliest index',
    uniform='numpy.rint(numpy.linspace(0, total_frames-1, 32)).astype(int)',
    model_image_resampling='RGB, PIL NEAREST, long edge 512, JPEG quality 95',
    denominator='all 46 old scenes x 32 selected frames = 1472; also report 45 scenes with new questions',
    stop='If >5% unmatched, stop without model calls; do not broaden the search or replace questions.')


def freeze_protocol():
    files=[ROOT/'vsi_v2_frames.py', ROOT/'vsi_v2_prepare.py', ROOT/'vsi_v2_download.py',
           ROOT/'test_vsi_v2_offline.py',ROOT/'marker_removal.py',OUT/'selection.json',
           ROOT/'results/vsi_v1/input_manifest.json',ROOT/'results/vsi_v1/asset_manifest.json']
    record=dict(protocol=PROTOCOL,sources={str(f):sha(f) for f in files})
    path=OUT/'frame_matching_protocol.json'
    if path.exists():
        if read(path)!=record:raise ValueError('Frozen offline matching code/protocol changed')
    else:save(path,record)
    return record


def verify_protocol():
    record=read(OUT/'frame_matching_protocol.json')
    if record['protocol']!=PROTOCOL:raise ValueError('Frame protocol changed')
    for path, expected in record['sources'].items():
        if sha(path)!=expected:raise ValueError('Frozen matching source/input changed: '+path)


def width320(rgb):
    im=Image.fromarray(rgb)
    return np.asarray(im.resize((320,int(im.height*320/im.width)),Image.Resampling.BILINEAR))


def cropped(array,height):
    top=(array.shape[0]-height)//2
    return array[top:top+height]


def marker_exclusion(rgb):
    bgr=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR)
    singles,clusters,_=marker_removal.find_markers(bgr,with_clusters=True)
    mask=np.zeros(rgb.shape[:2],np.uint8)
    for m in singles:cv2.circle(mask,(round(m['x']),round(m['y'])),round(m['r'])+4,255,-1)
    for m in clusters:
        x,y,w,h=m['bbox']
        cv2.rectangle(mask,(max(0,x-4),max(0,y-4)),(min(mask.shape[1]-1,x+w+4),min(mask.shape[0]-1,y+h+4)),255,-1)
    small=np.asarray(Image.fromarray(mask).resize((320,int(rgb.shape[0]*320/rgb.shape[1])),Image.Resampling.NEAREST))
    return cv2.dilate(small,np.ones((7,7),np.uint8))>0


def masked_ssim(marked, raw, excluded):
    height=min(marked.shape[0],raw.shape[0])
    a,b= cropped(marked,height),cropped(raw,height)
    valid=~cropped(excluded,height).copy()
    valid[:3]=False;valid[-3:]=False;valid[:,:3]=False;valid[:,-3:]=False
    if valid.sum()<a.shape[0]*a.shape[1]*0.5:raise ValueError('Too little unmasked area')
    _,field=structural_similarity(a,b,full=True,**PROTOCOL['ssim'])
    return float(field.mean(axis=2)[valid].mean())


def video_frame(cap, index, total):
    if not 0<=index<total:return None
    if not cap.set(cv2.CAP_PROP_POS_FRAMES,index):raise ValueError('Video seek failed')
    ok,bgr=cap.read()
    if not ok:raise ValueError('Video frame could not be decoded')
    if abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-(index+1))>0.1:raise ValueError('Decoder position mismatch')
    return cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)


def best_near(cap,k,total,marked,excluded):
    low,high=max(0,k-60),min(total-1,k+60)
    if low>high:return None,None
    if not cap.set(cv2.CAP_PROP_POS_FRAMES,low):raise ValueError('Video seek failed')
    best=None
    for index in range(low,high+1):
        ok,bgr=cap.read()
        if not ok:raise ValueError('Video search decode failed')
        if abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-(index+1))>0.1:raise ValueError('Search decoder position mismatch')
        score=masked_ssim(marked,width320(cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB)),excluded)
        rank=(score,-abs(index-k),-index)
        if best is None or rank>best[0]:best=(rank,index,score)
    return best[1],best[2]


def prepare_api_image(rgb,path):
    im=Image.fromarray(rgb).convert('RGB')
    scale=min(1,512/max(im.size))
    im=im.resize((int(im.width*scale),int(im.height*scale)),Image.Resampling.NEAREST)
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():raise FileExistsError('Unreceipted existing extracted frame: '+str(path))
    im.save(path,quality=95)
    return dict(path=str(path),sha256=sha(path),width=im.width,height=im.height)


def align_scene(scene,entry,assets,video):
    verify_protocol()
    destination=OUT/'frame_matches'/f'{scene}.json'
    if destination.exists():
        result=read(destination)
        if result['video_sha256']!=sha(video['path']):raise ValueError('Video changed')
        for row in result['frames']+result['uniform']:
            if row.get('image') and sha(row['image']['path'])!=row['image']['sha256']:raise ValueError('Extracted frame changed')
        return result
    if sha(video['path'])!=video['sha256']:raise ValueError('Video changed')
    cap=cv2.VideoCapture(video['path']);total=video['frames']
    originals=[assets[rel] for rel in entry['originals'][1:]]
    if len(originals)!=32:raise ValueError('Expected 32 marked frames')
    keys=[int(Path(row['path']).stem) for row in originals]
    if keys!=sorted(keys):raise ValueError('Old marked order is not chronological')
    prepared=[]
    for asset in originals:
        if sha(asset['local_path'])!=asset['sha256']:raise ValueError('Marked original changed')
        with Image.open(asset['local_path']) as image:rgb=np.asarray(image.convert('RGB'))
        prepared.append((width320(rgb),marker_exclusion(rgb)))
    probes=[]
    for pos in PROTOCOL['probe_positions']:
        raw=video_frame(cap,keys[pos],total)
        score=masked_ssim(*[prepared[pos][0],width320(raw),prepared[pos][1]]) if raw is not None else None
        probes.append(dict(position=pos,original_frame=keys[pos],video_frame=keys[pos] if raw is not None else None,ssim=score))
    # Missing/out-of-range probes cannot establish identity.
    median=float(np.median([r['ssim'] if r['ssim'] is not None else -1 for r in probes]))
    identity=median>=0.8
    frames=[]
    for pos,(asset,k,(marked,excluded)) in enumerate(zip(originals,keys,prepared,strict=True)):
        record_path=LOCAL/'frame_receipts'/scene/f'{pos:02d}.json'
        if record_path.exists():
            row=read(record_path)
            if row['original_sha256']!=asset['sha256'] or row['identity_confirmed']!=identity:raise ValueError('Partial matching receipt changed')
            if row.get('image') and sha(row['image']['path'])!=row['image']['sha256']:raise ValueError('Partial image changed')
            frames.append(row);continue
        raw=video_frame(cap,k,total)
        direct=masked_ssim(marked,width320(raw),excluded) if raw is not None else None
        search=not identity or direct is None or direct<0.6
        chosen,score=best_near(cap,k,total,marked,excluded) if search else (k,direct)
        row=dict(scene_id=scene,position=pos,original_frame=k,original=asset['local_path'],original_sha256=asset['sha256'],
                 video_frame=chosen,ssim=score,direct_ssim=direct,searched=search,identity_confirmed=identity,
                 matched=score is not None and score>=0.6)
        if chosen is not None:
            row['image']=prepare_api_image(video_frame(cap,chosen,total),LOCAL/'raw_g32'/scene/f'{pos:02d}_k{k}_v{chosen}.jpg')
        save(record_path,row);frames.append(row)
    uniform=[]
    for pos,index in enumerate(np.rint(np.linspace(0,total-1,32)).astype(int)):
        record_path=LOCAL/'uniform_receipts'/scene/f'{pos:02d}.json'
        if record_path.exists():
            row=read(record_path)
            if row['video_frame']!=int(index) or sha(row['image']['path'])!=row['image']['sha256']:raise ValueError('Uniform receipt changed')
        else:
            row=dict(position=pos,video_frame=int(index),image=prepare_api_image(video_frame(cap,int(index),total),LOCAL/'raw_u32'/scene/f'{pos:02d}_v{index}.jpg'))
            save(record_path,row)
        uniform.append(row)
    cap.release()
    indices=[r['video_frame'] for r in frames if r['video_frame'] is not None]
    result=dict(scene_id=scene,video_sha256=video['sha256'],video_frames=total,fps=video['fps'],
        probes=probes,probe_median_ssim=median,identity_confirmed=identity,frames=frames,uniform=uniform,
        inversions=sum(b<a for a,b in zip(indices,indices[1:])),duplicate_selected_video_indices=len(indices)-len(set(indices)),
        matched=sum(r['matched'] for r in frames),unmatched=sum(not r['matched'] for r in frames),
        original_filename_first_percent=100*keys[0]/(total-1),original_filename_last_percent=100*keys[-1]/(total-1),
        chosen_first_percent=100*min(indices)/(total-1) if indices else None,
        chosen_last_percent=100*max(indices)/(total-1) if indices else None)
    save(destination,result)
    print(dict(scene=scene,probe_median=round(median,4),identity=identity,unmatched=result['unmatched']),flush=True)
    return result


def contact_sheet(results):
    selected=random.Random(1).sample(sorted(results),6)
    canvas=Image.new('RGB',(3*384,6*320),'white');draw=ImageDraw.Draw(canvas)
    rows=[]
    for n,scene in enumerate(selected):
        pos=[0,16,31,0,16,31][n];entry=results[scene];matched=entry['frames'][pos];uniform=entry['uniform'][pos]
        paths=[matched['original'],matched.get('image',{}).get('path'),uniform['image']['path']]
        labels=[f'Marked {scene} k={matched["original_frame"]}',
                f'Raw nearest v={matched["video_frame"]} SSIM={matched["ssim"]:.3f}' if matched['ssim'] is not None else 'No frame in search window',
                f'Uniform ordinal={pos} v={uniform["video_frame"]}']
        for col,(path,label) in enumerate(zip(paths,labels,strict=True)):
            draw.text((col*384+5,n*320+5),label,fill='black')
            if path:
                with Image.open(path) as image:
                    image=image.convert('RGB');image.thumbnail((376,282),Image.Resampling.BILINEAR)
                    canvas.paste(image,(col*384+4,n*320+30))
        rows.append(dict(scene_id=scene,position=pos,original_frame=matched['original_frame'],video_frame=matched['video_frame'],uniform_frame=uniform['video_frame']))
    path=OUT/'frame_contact_sheet.jpg'
    if path.exists():raise FileExistsError(path)
    canvas.save(path,quality=95)
    return dict(path=str(path),sha256=sha(path),seed=1,samples=rows)


def report(results):
    selection=read(OUT/'selection.json');question_scenes={r['scene_id'] for r in selection['eligible']}
    frames=[r for s in results.values() for r in s['frames']]
    total=len(frames);bad=sum(not r['matched'] for r in frames)
    gate=dict(frames=total,unmatched=bad,unmatched_rate=bad/total,threshold=0.05,passed=bad/total<=0.05)
    def stats(values):return dict(median=float(np.median(values)),minimum=float(min(values)),maximum=float(max(values))) if values else None
    verified=[s for s in results.values() if not s['unmatched']]
    summary=dict(gate=gate,scenes=len(results),identity_confirmed_scenes=sum(s['identity_confirmed'] for s in results.values()),
        scenes_all32_matched=len(verified),probe_median_ssim=stats([s['probe_median_ssim'] for s in results.values()]),
        original_filename_first_percent=stats([s['original_filename_first_percent'] for s in results.values()]),
        original_filename_last_percent=stats([s['original_filename_last_percent'] for s in results.values()]),
        verified_scene_first_percent=stats([s['chosen_first_percent'] for s in verified]),
        verified_scene_last_percent=stats([s['chosen_last_percent'] for s in verified]),
        question_scene_frames=32*len(question_scenes),question_scene_unmatched=sum(s['unmatched'] for key,s in results.items() if key in question_scenes),
        below_threshold=[dict(scene_id=r['scene_id'],original_frame=r['original_frame'],video_frame=r['video_frame'],ssim=r['ssim']) for r in frames if not r['matched']],
        contact_sheet=contact_sheet(results),api_calls=0,model_cost_cny=0)
    save(OUT/'frame_match.json',summary)
    fmt=lambda x:'不适用（无全部32帧通过的场景）' if x is None else f'中位数 {x["median"]:.2f}%，最小值 {x["minimum"]:.2f}%，最大值 {x["maximum"]:.2f}%'
    lines=['# vsi_v2 原视频帧对应检查','',
        f'**结果：{"通过" if gate["passed"] else "停止，不调用模型"}。** {total} 帧中 {bad} 帧对不上（{bad/total:.2%}），阈值为不超过5%。',
        f'46场景的3帧探针中位SSIM≥0.8：{summary["identity_confirmed_scenes"]}/46；全部32帧匹配：{len(verified)}/46。',
        f'实际有新题的45场景：{summary["question_scene_unmatched"]}/{summary["question_scene_frames"]}帧对不上。',
        '','## 方法（看匹配结果前固定）','',
        '零基帧号k；每场景取32帧清单的第0、16、31项作探针。原图与视频均缩到宽320，RGB SSIM，7×7均匀窗口。1296×968与640×480缩放后高度差1像素，居中裁剪到共同高度。',
        '原分辨率检测圆点和重叠簇；圆点r+4、簇边框+4排除，缩放后再膨胀3像素，且不计算图像外3像素边界。未做空间配准或时间重采样。',
        '探针中位数<0.8时，每个目标帧在k±60内穷举。其余场景的单帧直接SSIM<0.6也在同一窗口查找后才判未匹配。最优仍<0.6、或整个窗口越界，计为对不上。',
        'SSIM、原始帧号、最终候选帧号和匹配状态均逐帧保存在frame_matches/。未匹配帧的最佳候选不当作有效R_G32输入。','',
        '## 覆盖视频范围','',
        '直接用GPT4Scene文件名除以视频总帧数减一（仅诊断未经确认的k映射，不代表真实覆盖）：',
        '- 首帧：'+fmt(summary['original_filename_first_percent']),
        '- 尾帧：'+fmt(summary['original_filename_last_percent']),
        '只在32帧全部通过的场景计算已核实的视频位置：',
        '- 首帧：'+fmt(summary['verified_scene_first_percent']),
        '- 尾帧：'+fmt(summary['verified_scene_last_percent']),
        '没有通过匹配的场景不能据文件名断言其是否覆盖视频开头。R_U32使用np.rint(np.linspace(0,N-1,32))，明确包含视频首尾帧。','',
        '## 逐场景结果','',
        '| 场景 | 视频帧数 | FPS | 三探针中位SSIM | 对不上/32 |','|---|---:|---:|---:|---:|']
    for scene,s in sorted(results.items()):lines.append(f'| {scene} | {s["video_frames"]} | {s["fps"]:g} | {s["probe_median_ssim"]:.4f} | {s["unmatched"]} |')
    lines+=['','6组对照拼图：frame_contact_sheet.jpg（左：GPT4Scene原帧；中：允许窗口内最佳视频候选；右：同序位均匀抽帧）。',
        '视频、原视频抽帧、数据集标注均留在忽略目录；仓库只保留清单、SHA256、检查代码和诊断结果。',
        '本轮到此为止调用模型0次，模型费用¥0。所有下载和匹配记录保留。']
    with (OUT/'FRAME_MATCH.md').open('x') as stream:stream.write('\n'.join(lines)+'\n')
    print(gate,flush=True)
    return summary


def main():
    verify_protocol();cv2.setNumThreads(1)
    manifest=read(ROOT/'results/vsi_v1/input_manifest.json')
    assets={a['path']:a for a in read(ROOT/'results/vsi_v1/asset_manifest.json')['images']}
    videos=read(OUT/'video_manifest.json')['videos']
    results={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(align_scene,scene,entry,assets,videos[scene]):scene for scene,entry in manifest['scenes'].items()}
        for future in as_completed(jobs):results[jobs[future]]=future.result()
    result=report(results)
    return 0 if result['gate']['passed'] else 3


if __name__=='__main__':
    if '--freeze' in sys.argv:freeze_protocol()
    else:raise SystemExit(main())
