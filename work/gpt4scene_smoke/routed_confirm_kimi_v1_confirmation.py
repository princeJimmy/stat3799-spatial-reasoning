"""Prepare the amended Kimi holdouts, seal both parsers' predictions, then score them."""
import argparse
from collections import Counter
import math
from pathlib import Path
from statistics import mean
from PIL import Image

import routed_confirm_kimi_v1_calibration as cal
import routed_confirm_kimi_v1_revised as r
import routed_confirm_v1 as rt
import routed_confirm_v1_inputs as prior
import routed_confirm_v1_analysis as original
from vsi_v1_analysis import inference, holm
from vsi_metric_confirm_v2_analysis import fixed_effect


GROUPS=(1,2)
TASKS={'H1':None,'H2':rt.DIST,'H3':rt.ROOM,'H4':rt.SIZE}
NAMES={None:'合计',rt.DIST:'绝对距离',rt.ROOM:'房间面积',rt.SIZE:'物体尺寸'}
MODES=('primary','original')
PRED=r.AM/'predictions.json'


def historical(path):
    r.committed(path,r.PRIOR_COMMIT)
    return r.read(path)


def base_cell(q,group,arm,frame_kind,manifest,objects,dimensions):
    scene=q['scene_name']
    c=prior.vsi.make_cell(q,'formal',frame_kind,manifest['scenes'][scene],manifest['images'])
    if arm=='RL':
        c['prompt']=rt.list_prompt(q,objects)
    c['prompt_sha256']=r.old.digest(c['prompt'])
    allowance=512+len(c['prompt'].encode())
    for path,expected in zip(c['images'],c['image_sha256'],strict=True):
        if path not in dimensions:
            r.require(r.sha(path)==expected,'Unverified original video frame')
            with Image.open(path) as im:
                w,h=im.size
            dimensions[path]=(expected,math.ceil(w/14)*math.ceil(h/14)+8)
        r.require(dimensions[path][0]==expected,'Conflicting reference frame digest')
        allowance+=dimensions[path][1]
    c.update(cell_id=f'holdout{group}_kimi_{arm}_{scene}_{q["id"]}',arm=arm,config='kimi_'+arm,
             model_key='kimi',generation=dict(r.k.GENERATE),reserved_cost_microcny=4*allowance+21*256)
    return c


def formal_plan():
    cal.analysis_guard()
    for p in (r.OUT/'CALIBRATION.md',r.OUT/'PREREGISTRATION.md',cal.CAL):
        r.verify_sidecar(p)
        r.committed(p,'HEAD');r.committed(p,'origin/main')
    values=r.read(cal.CAL); enabled=values['enable_size_list']
    selection=historical(prior.OUT/'selection.json')
    frozen=historical(prior.OUT/'freeze.json')
    pools_file=prior.OUT/'candidates.json'
    pools=historical(pools_file)
    r.require(frozen['sources'][str(pools_file)]==r.sha(pools_file),'Candidate hash differs')
    questions,_=prior.select()  # Only public question columns; never project ground_truth.
    by_id={q['id']:q for group in GROUPS for q in questions[group]}
    subjects=selection['subjects']
    r.require(len(subjects)==len(by_id)==386 and set(by_id)=={s['id'] for s in subjects}==set(map(int,pools)),
              'Original two holdout sets differ')
    previous_list_plan=historical(prior.OUT/'test_request_plan.json')
    previous_lists={c['qid']:c for c in previous_list_plan['cells'] if c['arm']=='RL'}
    baselines={(s['group'],s['id']):s for s in subjects}
    sources={str(path):r.sha(path) for path in (r.AM/'analysis_rules.json',r.AM/'transport_fix.json',
              r.AM/'development_plan.json',r.OUT/'CALIBRATION.md',cal.CAL,r.OUT/'PREREGISTRATION.md',
              prior.OUT/'selection.json',pools_file,prior.OUT/'test_request_plan.json')}
    sources.update(r.read(r.AM/'analysis_rules.json')['sources'])
    sources.update({str(r.ROOT/name):v for name,v in r.old.method_guard()['sources'].items()})
    cells=[];dimensions={}
    for group in GROUPS:
        folder=prior.HELD[group]
        for name in ('input_manifest.json','object_lists.json'):
            p=folder/name
            r.require(r.sha(p)==frozen['sources'][str(p)],'Historical source differs: '+name)
            sources[str(p)]=r.sha(p)
        manifest=r.read(folder/'input_manifest.json');objects=r.read(folder/'object_lists.json')['lists']
        frame_kind='R_G32' if group==1 else 'R_U32'
        for q in questions[group]:
            n=q['id'];s=baselines[(group,n)];scene=q['scene_name'];task=rt.template(q['question'])
            r.require((scene,task)==(s['scene_id'],s['task']),'Question template or scene differs')
            paths=manifest['scenes'][scene][frame_kind]
            hashes=[manifest['images'][p] for p in paths]
            r.require(r.engine.canonical_sha(hashes)==s['ordered_image_hash'],'Original frame sequence differs')
            for arm in (('R','RL') if enabled and task==rt.SIZE else ('R',)):
                c=base_cell(q,group,arm,frame_kind,manifest,objects[scene],dimensions)
                if arm=='RL':
                    old=previous_lists[n]
                    r.require(c['image_sha256']==old['image_sha256'] and c['prompt_sha256']==old['prompt_sha256'],
                              'Version-b list differs from original held-out request')
                else:
                    r.require(c['prompt_sha256']==s['prompt_sha256'],'Original baseline prompt differs')
                cells.append(r.amend_cell(c,'formal',group=group))
    r.require(Counter(c['arm'] for c in cells)==({'R':386,'RL':145} if enabled else {'R':386}),
              'Wrong formal count')
    original_dev,_=r.load('development')
    r.save_plan('formal',cells,[],original_dev['endpoint'],sources,dict(group_counts=[184,202],
           calibration_sha256=r.sha(cal.CAL),enable_size_list=enabled,coefficient=values['coefficient'],
           hypotheses=4 if enabled else 3,targets_read=False))


def numeric_text(answer,task,original_parser):
    n=r.parsed(answer,task,original=original_parser)
    return '' if n is None else str(n)


def route(task,base,listed,pool,coefficient,enabled,original_parser):
    baseline=numeric_text(base,task,original_parser)
    if task==rt.DIST:
        trace=rt.fusion.instance_predictions(baseline,pool)['C1']
    elif task==rt.ROOM:
        corrected=rt.corrected(baseline,task,coefficient)
        trace=rt.fusion.fuse(baseline,corrected,task,pool['unique'],corrected=True)
    elif task==rt.SIZE and enabled:
        if listed is None:return dict(R=baseline),None
        trace={'answer':numeric_text(listed,task,original_parser),'reason':'size_with_list'}
    else:
        trace={'answer':baseline,'reason':'baseline_identity'}
    return dict(R=baseline,route=trace['answer']),trace


def seal():
    rows=cal.closed_records('formal',published=True)
    cal.analysis_guard();r.verify_sidecar(cal.CAL)
    values=r.read(cal.CAL);enabled=values['enable_size_list']
    subjects=historical(prior.OUT/'selection.json')['subjects']
    pools=historical(prior.OUT/'candidates.json')
    index={(v['qid'],v['arm']):v for v in rows}
    result=[];excluded=[]
    for s in subjects:
        n=s['id'];task=s['task'];group=s['group'];scene=s['scene_id']
        base=index[(n,'R')];listed=index.get((n,'RL'));pool=pools[str(n)]
        required=[base]+([listed] if task==rt.SIZE and enabled else [])
        r.require(all(x and x['group']==group and x['scene_id']==scene and x['question_type']==task for x in required),
                  'Response does not match holdout identity')
        for record in required:
            if record['status']!='ok':
                excluded.append(dict(qid=n,group=group,arm=record['arm'],cell=record['cell_id'],status=record['status']))
        outputs={};traces={}
        for mode in MODES:
            answer={};trace=None
            if base['status']=='ok':
                with_list=(listed['answer'] or '') if listed and listed['status']=='ok' else None
                answer,trace=route(task,base['answer'] or '',with_list,pool,values['coefficient'],enabled,mode=='original')
            outputs[mode]=answer;traces[mode]=trace
        result.append(dict(qid=n,group=group,scene_id=scene,question_type=task,mode=pool['mode'],
                    geometric_coverage=bool(pool['unique']['covered']) if task==rt.ROOM else
                        pool['mode'] in ('unique','multiple') if task==rt.DIST else None,
                    baseline_cell=base['cell_id'],list_cell=listed['cell_id'] if listed else None,
                    outputs=outputs,traces=traces))
    r.require(len(result)==386,'Missing formal predictions')
    r.put(PRED,result);r.sidecar(PRED)
    r.put(r.AM/'exclusions.json',excluded)


def compare(rows):
    paired=sorted((v for v in rows if {'R','route'}<=v['scores'].keys()),key=lambda v:v['qid'])
    deltas=[v['scores']['route']-v['scores']['R'] for v in paired]
    a=inference(deltas,[v['scene_id'] for v in paired])
    return dict(a,eligible=len(rows),paired_ids=[v['qid'] for v in paired],deltas=deltas,
                baseline=mean(v['scores']['R'] for v in paired) if paired else None,
                router=mean(v['scores']['route'] for v in paired) if paired else None)


def summary(rows,enabled):
    primary={};by_task={};groups={}
    for g in GROUPS:
        subset=[x for x in rows if x['group']==g]
        by_task[g]={h:compare([x for x in subset if task is None or x['question_type']==task]) for h,task in TASKS.items()}
        hypotheses={h:dict(result) for h,result in by_task[g].items() if h!='H4' or enabled}
        r.require(all(s['p'] is not None for s in hypotheses.values()),'No pairs for a registered hypothesis')
        for (name,result),p_adj in zip(hypotheses.items(),holm([a['p'] for a in hypotheses.values()]),strict=True):
            result['p_holm']=p_adj
        primary[g]=hypotheses
        distance=[x for x in subset if x['question_type']==rt.DIST]
        groups[g]={mode:compare([v for v in distance if v['mode']==mode]) for mode in ('unique','multiple','unmatched_or_rejected')}
    pooled={h:fixed_effect([(str(g),primary[g][h]['deltas']) for g in GROUPS]) for h in primary[1]}
    return dict(primary=primary,by_task=by_task,distance_groups=groups,pooled=pooled)


def cross_model(rows):
    hist={'q3':r.ROOT/'results/routed_confirm_q3_v1/per_question.json','q36':prior.OUT/'per_question.json'}
    models={'Kimi':{(v['group'],v['qid']):(v['question_type'],v['scene_id'],v['scores']) for v in rows}}
    for name,path in hist.items():
        data=historical(path)
        models[name]={(v['group'],v['qid']):(v['task'],v['scene'],v['scores']) for v in data}
    r.require(all(m.keys()==models['Kimi'].keys() for m in models.values()),'Model samples differ')
    result=[]
    for g in GROUPS:
        for task in [None,*rt.TASKS]:
            keys=[key for key,(t,scene,_) in models['Kimi'].items() if key[0]==g and (task is None or t==task)]
            r.require(all(len({m[k][:2] for m in models.values()})==1 for k in keys),'Historical question identity differs')
            paired=[k for k in keys if all({'R','route'}<=m[k][2].keys() for m in models.values())]
            record={'group':g,'task':task,'n':len(paired),'paired_ids':sorted(k[1] for k in paired),'models':{}}
            for name,model in models.items():
                a=mean(model[key][2]['R'] for key in paired) if paired else None
                b=mean(model[key][2]['route'] for key in paired) if paired else None
                record['models'][name]={'R':a,'route':b,'gain':b-a if paired else None}
            result.append(record)
    return result


def analyze():
    cal.analysis_guard();r.verify_sidecar(PRED);r.verify_sidecar(cal.CAL)
    for p in (PRED,PRED.with_suffix('.sha256')):
        r.committed(p,'HEAD');r.committed(p,'origin/main')
    rows=r.read(PRED);selection=historical(prior.OUT/'selection.json')
    targets=cal.scoped_targets(selection['reference_path'],selection['reference_sha256'],rows)
    scores={};per_question={}
    values=r.read(cal.CAL);enabled=values['enable_size_list']
    for mode in MODES:
        scored=[]
        for row in rows:
            task=row['question_type'];n=row['qid'];a=row['outputs'][mode]
            metrics={key:r.k.official.score(txt,task,targets[n]) for key,txt in a.items()}
            r.require(all(0<=v<=1 for v in metrics.values()),'Invalid MRA')
            scored.append(dict(qid=n,group=row['group'],scene_id=row['scene_id'],question_type=task,
                               mode=row['mode'],scores=metrics))
        per_question[mode]=scored;scores[mode]=summary(scored,enabled)
    coverage={}
    for g in GROUPS:
        coverage[g]={}
        for task in (rt.DIST,rt.ROOM):
            rr=[v for v in rows if v['group']==g and v['question_type']==task]
            coverage[g][task]=dict(n=len(rr),covered=sum(v['geometric_coverage'] for v in rr))
    result=dict(analyses=scores,coverage=coverage,three_models=cross_model(per_question['primary']),
            calibration=values,cost=r.costs(),prediction_sha256=r.sha(PRED),exclusions=r.read(r.AM/'exclusions.json'))
    r.put(r.AM/'per_question.json',per_question)
    r.put(r.OUT/'scores.json',result)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('freeze','seal','score'))
    {'freeze':formal_plan,'seal':seal,'score':analyze}[p.parse_args().action]()
