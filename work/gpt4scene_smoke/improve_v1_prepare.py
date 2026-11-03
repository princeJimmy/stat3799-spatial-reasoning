#!/usr/bin/env python3
import argparse,collections,hashlib,json,random,re,shutil
from pathlib import Path
import baseline_v1 as b
from improve_v1_rules import classify,old_classify,question_only
ROOT=b.ROOT;OUT=ROOT/'results/improve_v1';BASE=ROOT/'results/baseline_v1';FINALBASE=BASE/'resume_20261102_01/final'
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):
 p=Path(p);assert p.is_relative_to(OUT);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def normq(q):return ' '.join(question_only(q).casefold().split())
def freeze():
 assert not (OUT/'dev_set.json').exists()
 scenes=set(read(BASE/'sampling_plan.json')['excluded_scenes']);used=set();texts=set();sources=[]
 def walk(x,scene=None):
  if isinstance(x,dict):
   scene=x.get('scene_id',scene)
   if scene in scenes:
    for key in ['qid','question_id']:
     if key in x and x[key] is not None:used.add((scene,str(x[key])))
    for key in ['question','prompt','english_question','original_question']:
     if isinstance(x.get(key),str):texts.add((scene,normq(x[key].split('Question:')[-1])))
   for v in x.values():walk(v,scene)
  elif isinstance(x,list):
   for v in x:walk(v,scene)
 for p in sorted((ROOT/'results').rglob('*.json')):
  if p.is_relative_to(OUT) or p.is_relative_to(BASE) or 'metadata_sources' in p.parts or 'deps' in p.parts:continue
  try:
   before=len(used)+len(texts);walk(read(p))
   if len(used)+len(texts)>before:sources.append(dict(path=str(p),sha256=sha(p)))
  except (ValueError,UnicodeError):pass
 walk(read(ROOT/'analysis/audit_cell_index.json'))
 rows=read(ROOT/'data/annotation/scanqa_val.json')
 available=[dict(x,question_type=classify(x['prompt'])) for x in rows if x['scene_id'] in scenes and (x['scene_id'],str(x['qid'])) not in used and (x['scene_id'],normq(x['prompt'])) not in texts]
 # Same-scene duplicated question text is sampled at most once, keep deterministic first qid.
 unique={}
 for x in sorted(available,key=lambda r:(r['scene_id'],str(r['qid']))):unique.setdefault((x['scene_id'],normq(x['prompt'])),x)
 selected,counts=b.stratified(list(unique.values()),200,minimum=10)
 test_scenes={x['scene_id'] for x in read(BASE/'eval_set.json')};assert not {x['scene_id'] for x in selected}&test_scenes
 write(OUT/'dev_set.json',selected);write(OUT/'eval_set.json',selected)
 write(OUT/'historical_exclusions.json',dict(ids=sorted(used),scene_question_texts=sorted(texts),sources=sources))
 plan=dict(created_at=b.now(),seed=0,dev_scenes=sorted(scenes),eligible_questions=len(unique),dev_n=200,dev_type_counts=counts,dev_scene_count=len({x['scene_id'] for x in selected}),test_scene_overlap=0,dev_set_sha256=sha(OUT/'dev_set.json'),eval_set_sha256=sha(OUT/'eval_set.json'),test_set_sha256=sha(BASE/'eval_set.json'),rules_sha256=sha(ROOT/'improve_v1_rules.py'),historical_exclusion_sha256=sha(OUT/'historical_exclusions.json'),eligibility='23 historical scenes; exclude all prior result/plan identifiers and same-scene question text; deduplicate same-scene question text before seed0 stratified sampling')
 write(OUT/'sampling_plan.json',plan);(OUT/'dev_set.sha256').write_text(plan['dev_set_sha256']+'  dev_set.json\n')
 # Mechanical offline retyping only. Selection code never reads this output.
 table=['# Baseline A/P按新题型离线重统计\n\n规则：improve_v1_rules.classify。只替换问题类型，不改答案或指标；不用于候选或最终方案选择。\n\n|配置|新题型|n|严格EM|官方EM@1|refined EM|\n|---|---|---:|---:|---:|---:|\n'];stats=[]
 for c in ['A','P']:
  rr=read(FINALBASE/f'scores_{c}.json')['rows']
  for t in sorted({classify(x['prompt']) for x in rr}):
   ss=[x for x in rr if classify(x['prompt'])==t];row=dict(config=c,type=t,n=len(ss),strict_em=sum(x['strict_em'] for x in ss)/len(ss),official_em=sum(x['EM1'] for x in ss)/len(ss),refined_em=sum(x['EM1_refined'] for x in ss)/len(ss));stats.append(row);table.append(f"|{c}|{t}|{len(ss)}|{row['strict_em']:.2%}|{row['official_em']:.2%}|{row['refined_em']:.2%}|\n")
 (OUT/'retyped_baseline.md').write_text(''.join(table));write(OUT/'retyped_baseline.json',stats)
 (OUT/'question_type_rules.md').write_text('''# 新题型规则

函数improve_v1_rules.classify先去掉数据附带的答案指令，规范化Unicode/空白/what’s缩写。明确what/which color/colour、what is/are the color(s)归颜色；how many归计数；where及what/which引导的location/position/direction/side/room/area/part/corner/section/level问句归位置（允许in/on/at/to/from前置）。其他what/which仍为其他what/which，其余为其他问句。

保守区分：What is on the wall?、What is located beside the door?、Which chair is blue?询问物体身份，不是位置或颜色本身；What is the location of the chair?、On what part ... located?询问位置。规则不读取答案、模型输出或测试指标。单元测试覆盖上述边界。

S1仅去显式<OBJ###>/object ID N/obj N、Frame N标记，及非计数题的纯阿拉伯数字；不擅自删除短语中普通数字（如room3），不把英文数字词视为物体ID，不利用参考答案。
''')
 print('frozen dev',counts,'scenes',plan['dev_scene_count'],'eligible',len(unique),flush=True)
def assets():
 rows=read(OUT/'dev_set.json');manifest=read(ROOT/'data/annotation/selected_images_mark_3D_val_32.json');copied=0
 for s in {x['scene_id'] for x in rows}:
  for rel in manifest[s]:
   dst=OUT/'assets'/rel
   if dst.exists():continue
   for src in [ROOT/rel,BASE/'assets'/rel]:
    if src.exists():dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst);copied+=1;break
 print('reused existing source images',copied,flush=True)
 b.OUT=OUT
 # The shared image helper expects a repeat manifest; this development phase
 # has no repeated-run subset. The empty scaffold is not an experiment.
 if not (OUT/'repeat_subset.json').exists():write(OUT/'repeat_subset.json',[])
 b.assets(12)
 # Resolution ablation uses the same original images and identical NEAREST/JPEG95 preprocessing.
 from PIL import Image
 for s,entry in read(OUT/'input_manifest.json').items():
  paths=[]
  for j,rel in enumerate(entry['P_original_images']):
   dest=OUT/'inputs'/s/f'R384_{j:02d}_{Path(rel).name}'
   with Image.open(OUT/'assets'/rel) as im:
    im=im.convert('RGB');scale=min(1,384/max(im.size));im=im.resize((int(im.width*scale),int(im.height*scale)),Image.Resampling.NEAREST);im.save(dest,quality=95)
   paths.append(str(dest))
  write(OUT/'ablation_inputs'/f'{s}.json',dict(P=entry['P'],no_bev=entry['P'][1:],frames16=[entry['P'][0],*b.run.select_frames(entry['P'][1:],16)],frames8=[entry['P'][0],*b.run.select_frames(entry['P'][1:],8)],res384=paths))
 write(OUT/'asset_preparation.json',dict(completed_at=b.now(),source_images_copied=copied,dev_scene_count=len({x['scene_id'] for x in rows})))
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['freeze','assets']);a=ap.parse_args();{'freeze':freeze,'assets':assets}[a.stage]()
