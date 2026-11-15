"""Seal raw and routed predictions before the narrowly scoped confirmation scoring."""
import argparse
from collections import Counter
from statistics import mean

import router_v2_confirm_v1_inputs as i
import vsi_v1_scoring as official
from vsi_v1_analysis import inference, holm
from vsi_metric_confirm_v2_analysis import fixed_effect

OUT=i.OUT
PRIVATE=i.LOCAL/'runtime'
TASK_NAMES={i.REL:'相对距离',i.SIZE:'物体尺寸',i.DIST:'绝对距离',i.ROOM:'房间面积'}
HYPOTHESES={'H1':(i.REL,'A_min'),'H2':(i.SIZE,'C3')}


def inspect_response(r,q,m,arm):
    i.require((r['qid'],r['scene_id'],r['question_type'],r['model_key'],r['arm'],r['generation'])==
              (q['qid'],q['scene'],q['task'],m,arm,i.MODELS[m]), 'Archived response identity changed')
    i.require(len(r['images'])==len(r['image_sha256'])==32 and
              i.canonical_sha(r['image_sha256'])==q['ordered_image_hash'], 'Ordered frames differ')
    i.require(i.hashlib.sha256(r['prompt'].encode()).hexdigest()==r['prompt_sha256'] and
              (arm!='R' or r['prompt_sha256']==q['prompt_sha256']), 'Archived prompt mismatch')
    i.require(r['status'] in ('ok','transport_failure'), 'Nonterminal response')


def raw_answer(r):
    return (r.get('answer') or '') if r['status']=='ok' else None


def component_answers(task,model,raw,listed,pool):
    answers={}; traces={}
    if listed is not None:
        answers['L']=listed
    if raw is None:
        return answers,traces
    answers['R']=raw
    if task==i.REL:
        trace=i.ext.pick(raw,pool['answer'],pool['answer'] is not None,pool['reason'])
        traces['A_min']=trace
        answers['A_min']=trace['answer']
        if model=='q3': answers.update(V1=raw,V2=trace['answer'])
    else:
        i.require(task==i.SIZE,'Unknown evaluated component')
        sizes=i.ext.size_methods(raw,pool['components'])
        for name in (('C3',) if model=='q3' else ('C2','C3')):
            traces[name]=sizes[name]
            answers[name]=sizes[name]['answer']
        if model=='q3':
            answers['V2']=answers['C3']
            if listed is not None: answers['V1']=listed
    return answers,traces


def seal():
    sel=i.read(OUT/'selection.json')
    for stage in ('pilot','test'):
        i.load_plan(stage,False)
    new_closure=i.read(OUT/'RUN_CLOSED.json')
    i.verify(new_closure['record_hashes'])
    new_cells={c['cell_id']:c for c in i.load_plan('test',False)['cells']}
    reuse=i.read(OUT/'baseline_index.json')
    pools=i.read(OUT/'candidates.json')
    prior={m:{r['qid']:r for r in i.read(folder/'predictions.json')} for m,folder in i.ROUTES.items()}
    archived={m:i.read(d/'RUN_CLOSED.json')['record_hashes'] for m,d in i.ROUTES.items()}
    predictions=[]; failures=[]
    for q in sel['subjects']:
        g,qid,task,scene=q['group'],q['qid'],q['task'],q['scene']
        row=dict(group=g,qid=qid,scene=scene,task=task,models={})
        predictions.append(row)
        if task in (i.DIST,i.ROOM):
            src=prior['q3'][qid]
            i.require((src['group'],src['task'],src['scene'])==(g,task,scene),'Prior q3 prediction changed')
            answers={}
            if 'R' in src['answers']: answers['R']=src['answers']['R']
            if 'route' in src['answers']:
                answers['V1']=answers['V2']=src['answers']['route']
            row['models']['q3']=dict(answers=answers,prior_cell=src['baseline_cell'],traces={},
                                     source='routed_confirm_q3_v1 sealed predictions')
            continue
        pool=pools[str(qid)]
        if task==i.REL:
            row['geometric_coverage']=pool['answer'] is not None
            row['geometric_candidate']=pool['answer']
        else: row['geometric_coverage']=any(max(c['size'])>0 for c in pool['components'])
        for m in i.MODELS:
            if g==2 and task==i.REL:
                cid=f'test_{m}_R_{scene}_{qid}'
                p=PRIVATE/'responses'/(cid+'.json')
                i.verify({str(p):new_closure['record_hashes'][str(p)]})
                base=i.read(p)
                i.require(base['cell_sha256']==new_cells[cid]['cell_sha256'], 'New response plan mismatch')
            else:
                src=reuse[f'{m}_{qid}']
                i.verify({src['path']:src['sha256']})
                base=i.read(src['path'])
            inspect_response(base,q,m,'R')
            listed=None; list_cell=None
            if task==i.SIZE:
                src=prior[m][qid]
                p=i.ROUTES[m]/'local_data/runtime/responses'/(src['list_cell']+'.json')
                i.verify({str(p):archived[m][str(p)]})
                lr=i.read(p);inspect_response(lr,q,m,'RL')
                i.require(lr['prompt'].endswith('\n\n'+base['prompt']) and
                          base['cell_id']==src['baseline_cell'],'Old list/base mismatch')
                listed=raw_answer(lr);list_cell=lr['cell_id']
                if raw_answer(base) is not None:
                    i.require(src['answers']['R']==raw_answer(base) and
                              src['answers'].get('route')==listed, 'Prior routed size answer mismatch')
                if lr['status']!='ok': failures.append(dict(group=g,qid=qid,model=m,arm='L',cell=list_cell,status=lr['status']))
            if base['status']!='ok': failures.append(dict(group=g,qid=qid,model=m,arm='R',cell=base['cell_id'],status=base['status']))
            answers,traces=component_answers(task,m,raw_answer(base),listed,pool)
            row['models'][m]=dict(answers=answers,traces=traces,baseline_cell=base['cell_id'],list_cell=list_cell)
    i.require(len(predictions)==491 and len({x['qid'] for x in predictions})==491, 'Prediction scope mismatch')
    i.save(OUT/'predictions.json',predictions)
    i.text(OUT/'predictions.sha256',i.sha(OUT/'predictions.json')+'  predictions.json\n')
    i.save(OUT/'exclusions.json',failures)
    i.save(OUT/'analysis_freeze.json',dict(
        sources={str(p):i.sha(p) for p in (i.ROOT/'router_v2_confirm_v1_analysis.py',i.ROOT/'test_router_v2_confirm_v1.py',
                    i.ROOT/'test_router_v2_confirm_v1_analysis.py',
                    OUT/'freeze.json',OUT/'exclusions.json',OUT/'predictions.json',OUT/'RUN_CLOSED.json')},
        reference_fields=['id','dataset','scene_name','question_type','ground_truth'],
        new_reference_ids=sorted(r['qid'] for r in predictions if r['task'] in (i.REL,i.SIZE)),
        prior_score_blob=sel['prior_score_git_blob'],references_opened=False))


def references(rows,freeze):
    import pyarrow.parquet as pq
    eligible={r['qid']:r for r in rows if r['task'] in (i.REL,i.SIZE)}
    i.require(sorted(eligible)==freeze['new_reference_ids'] and len(eligible)==250,'Wrong reference ID filter')
    sel=i.read(OUT/'selection.json')
    i.verify({str(i.uniform.REF):sel['reference_expected_sha256']})
    with i.uniform.REF.open('rb') as f:
        part=pq.read_table(f,columns=freeze['reference_fields'],filters=[
            ('id','in',sorted(eligible)),('dataset','=','scannet'),('question_type','in',[i.REL,i.SIZE])])
    result={}
    for q in part.to_pylist():
        r=eligible[q['id']]
        i.require(q['id'] not in result and (q['scene_name'],q['question_type'])==(r['scene'],r['task']),
                  'Reference projection mismatch')
        result[q['id']]=q['ground_truth']
    i.require(result.keys()==eligible.keys(),'Incomplete reference projection')
    return result


def score_rows(pred,targets,original):
    rows=[]
    for r in pred:
        task,qid=r['task'],r['qid']
        out={k:r[k] for k in ('group','scene','qid','task')}
        out['models']={}; rows.append(out)
        if task in (i.DIST,i.ROOM):
            source=original[qid]
            i.require((source['task'],source['scene'],source['group'])==(task,r['scene'],r['group']),'Wrong old score row')
            scores={}
            for key,old in (('R','R'),('V1','route'),('V2','route')):
                i.require((key in r['models']['q3']['answers'])==(old in source['scores']),'Old score availability changed')
                if old in source['scores']: scores[key]=source['scores'][old]
            out['models']['q3']=dict(scores=scores,covered={},tool_score={},source='imported archived item scores')
            continue
        out['geometric_coverage']=r['geometric_coverage']
        if task==i.REL and r['geometric_coverage']:
            out['geometry_only_tool_score']=official.score(r['geometric_candidate'],task,targets[qid])
        for m,x in r['models'].items():
            scores={k:official.score(s,task,targets[qid]) for k,s in x['answers'].items()}
            covered={k:t['covered'] for k,t in x['traces'].items()}
            tool={k:official.score(str(t['tool_candidate']),task,targets[qid]) for k,t in x['traces'].items() if t['covered']}
            i.require(all(0<=v<=1 for v in (*scores.values(),*tool.values())),'Official score outside range')
            out['models'][m]=dict(scores=scores,covered=covered,tool_score=tool)
    return rows


def comparison(rows,model,method,control,primary=False):
    pairs=sorted((r for r in rows if {method,control}<=r['models'].get(model,{}).get('scores',{}).keys()),key=lambda r:r['qid'])
    lhs=[r['models'][model]['scores'][method] for r in pairs]
    rhs=[r['models'][model]['scores'][control] for r in pairs]
    delta=[x-y for x,y in zip(lhs,rhs,strict=True)]
    stats=inference(delta,[r['scene'] for r in pairs],permutations=primary)
    if not primary: stats.pop('p')
    return dict(stats,eligible=len(rows),method=method,comparator=control,model=model,
                method_score=mean(lhs) if lhs else None,comparator_score=mean(rhs) if rhs else None,
                paired_ids=[r['qid'] for r in pairs],deltas=delta)


def coverage(rows,m,method):
    used=[r for r in rows if r['models'][m]['covered'].get(method,False)]
    b={}
    for model in i.MODELS:
        vals=[r['models'][model]['scores']['R'] for r in used if 'R' in r['models'][model]['scores']]
        b[model]=dict(n=len(vals),score=mean(vals) if vals else None)
    geometric_scores=[r['geometry_only_tool_score'] for r in rows if 'geometry_only_tool_score' in r]
    return dict(n_all=len(rows),geometry_n=sum(r['geometric_coverage'] for r in rows),
                relative_distance_geometry_only_score=mean(geometric_scores) if geometric_scores else None,
                covered_n=len(used),fraction=len(used)/len(rows),covered_ids=[r['qid'] for r in used],
                tool_score=mean(r['models'][m]['tool_score'][method] for r in used) if used else None,
                method_score=mean(r['models'][m]['scores'][method] for r in used) if used else None,baselines=b)


def summarize(rows):
    primary={}; second={}; covers={}; totals={}
    for g in (1,2):
        part=[r for r in rows if r['group']==g]
        groups={t:[r for r in part if r['task']==t] for t in i.TASKS}
        primary[g]={h:comparison(groups[t],'q3',m,'R',True) for h,(t,m) in HYPOTHESES.items()}
        arms=primary[g]
        for h,p in zip(arms,holm([v['p'] if v['p'] is not None else 1. for v in arms.values()]),strict=True):
            a=arms[h]
            a.update(p_holm=p if a['n'] else None,positive_supported=bool(a['n'] and p<.05 and a['difference']>0))
        definitions={'a':('q36',i.REL,'A_min','R'),'b_C3_R':('q36',i.SIZE,'C3','R'),
                     'b_C2_R':('q36',i.SIZE,'C2','R'),'b_C3_L':('q36',i.SIZE,'C3','L'),
                     'b_C2_L':('q36',i.SIZE,'C2','L'),'c':('q3',i.SIZE,'C3','L')}
        second[g]={k:comparison(groups[t],m,method,control) for k,(m,t,method,control) in definitions.items()}
        same=[r for r in part if {'R','V1','V2'}<=r['models']['q3']['scores'].keys()]
        second[g]['d_vs_base']=comparison(same,'q3','V2','R')
        second[g]['d_vs_v1']=comparison(same,'q3','V2','V1')
        for k in ('d_vs_base','d_vs_v1'):second[g][k]['eligible']=len(part)
        totals[g]={t:comparison(groups[t],'q3','V2','R') for t in (i.DIST,i.ROOM)}
        covers[g]={}
        for m in i.MODELS:
            applications=[(i.REL,'A_min'),(i.SIZE,'C3')]
            if m=='q36': applications.append((i.SIZE,'C2'))
            for t,method in applications:
                covers[g][m+'_'+method]=coverage(groups[t],m,method)
    meta={h:fixed_effect([(str(g),primary[g][h]['deltas']) for g in (1,2)]) for h in HYPOTHESES}
    return dict(primary=primary,secondary=second,coverage=covers,imported_tasks=totals,meta=meta)


def costs():
    from router_v2_confirm_v1_runtime import transport
    ledger=i.read(PRIVATE/'budget_ledger.json')
    rows=[i.read(p) for p in sorted((PRIVATE/'attempts').glob('*.json'))]
    groups={}
    for stage in ('pilot','test'):
        for m in i.MODELS:
            subset=[r for r in rows if r['cell_id'].startswith(stage+'_'+m+'_')]
            groups[stage+'_'+m]=dict(attempts=len(subset),retries=sum(r['attempt']>1 for r in subset),
                known_cny=sum(r['settled_known_microcny'] for r in subset)/1e6,
                unknown_cny=sum(r['uncertain_reserve_microcny'] for r in subset)/1e6,
                input_tokens=sum((r.get('usage') or {}).get('prompt_tokens',0) for r in subset),
                output_tokens=sum((r.get('usage') or {}).get('completion_tokens',0) for r in subset),
                http_statuses=dict(Counter(str(r.get('http_status')) for r in subset)))
            i.require(all((transport.known_cost(r['config'],r.get('usage')) or 0)==r['settled_known_microcny']
                          for r in subset), 'Pricing disagrees with ledger')
    known=sum(r['settled_known_microcny'] for r in rows)
    unknown=sum(r['uncertain_reserve_microcny'] for r in rows)
    i.require(known==round(1e6*ledger['known_settled_cny']) and unknown==round(1e6*ledger['uncertain_reserve_cny']) and
              known+unknown<=i.BUDGET*1e6 and len(rows)==ledger['attempts_started'] and
              len(rows)==sum(v['attempts'] for v in groups.values()), 'Unreconciled budget')
    return dict(known_cny=known/1e6,unknown_cny=unknown/1e6,exposure_cny=(known+unknown)/1e6,
                budget_cny=i.BUDGET,attempts=len(rows),retries=sum(r['attempt']>1 for r in rows),
                input_tokens=sum(v['input_tokens'] for v in groups.values()),
                output_tokens=sum(v['output_tokens'] for v in groups.values()),groups=groups)


def points(x,signed=False):
    if x is None: return '—'
    return format(100*x,'+.2f' if signed else '.2f')


def ci(x):
    return '—' if x is None else '['+', '.join(points(v,True) for v in x)+']'


def markdown(sc):
    p,s,c=sc['primary'],sc['secondary'],sc['coverage']
    lines=['# 两批留出题上的相对距离与尺寸路由确证','','## 两批确证与次要结果','',
           'q3 为 qwen3-vl-plus，q36 为 qwen3.6-plus-2026-04-02。相对距离使用选择题准确率，物体尺寸使用官方 MRA，'
           '均按题平均，满分 100。第一批基线为 R_G32，第二批为 R_U32。相对距离的 q36 A_min 仅作预定对照。','',
           '| 批次 | 题型 | 模型 | 方法 | 配对/入选 | 基线 | 方法得分 | 覆盖/入选 |',
           '|---|---|---|---|---:|---:|---:|---:|']
    for g in (1,2):
        cells=[(i.REL,p[g]['H1']),(i.REL,s[g]['a']),(i.SIZE,p[g]['H2']),(i.SIZE,s[g]['b_C3_R']),
               (i.SIZE,s[g]['b_C2_R'])]
        for t,v in cells:
            cv=c[g][v['model']+'_'+v['method']]
            lines.append(f"| {g} | {TASK_NAMES[t]} | {v['model']} | {v['method']} | {v['n']}/{v['eligible']} | "
                         f"{points(v['comparator_score'])} | {points(v['method_score'])} | "
                         f"{cv['covered_n']}/{cv['n_all']}（{100*cv['fraction']:.1f}%） |")
    lines+=['','**q3 确证检验。** H1 为相对距离 A_min 减基线，H2 为尺寸 C3 减基线；每批两项一起做 Holm 校正。','',
            '| 批次 | 假设 | 差值（分） | 按题 95% CI | Holm p | 按场景 95% CI | 正向增益 |',
            '|---|---|---:|---|---:|---|---|']
    for g in (1,2):
        for h,v in p[g].items():
            verdict='得到支持' if v['positive_supported'] else '未得到支持'
            adjusted='—' if v['p_holm'] is None else format(v['p_holm'],'.4f')
            lines.append(f"| {g} | {h} | {points(v['difference'],True)} | {ci(v['ci95'])} | {adjusted} | {ci(v['scene_ci95'])} | {verdict} |")
    for h,v in sc['meta'].items():
        if v['estimable']:
            lines+=['',f"两批 {h} 的逆方差加权固定效应合并值为 **{points(v['estimate'],True)} 分**，95% CI {ci(v['ci95'])}。"]
        else:
            lines+=['',f"两批 {h} 的固定效应合并无法估计（{v['reason']}）。"]
    lines+=['','**次要比较 (a)–(d)。** 附清单条件记为 +L。四类合计取看图、v1、v2 均有结果的同一批题，按题等权。','',
            '| 比较 | 批1 n | 批1 差值 | 批1 按题 CI | 批1 按场景 CI | 批2 n | 批2 差值 | 批2 按题 CI | 批2 按场景 CI |',
            '|---|---:|---:|---|---|---:|---:|---|---|']
    labels={'a':'q36 相对距离 A_min − 看图','b_C3_R':'q36 尺寸 C3 − 看图','b_C2_R':'q36 尺寸 C2 − 看图',
            'b_C3_L':'q36 尺寸 C3 − +L','b_C2_L':'q36 尺寸 C2 − +L','c':'q3 尺寸 C3 − +L',
            'd_vs_base':'q3 四类 v2 − 看图','d_vs_v1':'q3 四类 v2 − v1'}
    for k,label in labels.items():
        fields=[label]
        for g in (1,2):
            v=s[g][k]
            fields.extend([str(v['n']),points(v['difference'],True),ci(v['ci95']),ci(v['scene_ci95'])])
        lines.append('| '+' | '.join(fields)+' |')
    lines+=['','| 批次 | 四类共同配对 | 看图 | 路由器 v1 | 路由器 v2 |',
            '|---|---:|---:|---:|---:|']
    for g in (1,2):
        u,v=s[g]['d_vs_base'],s[g]['d_vs_v1']
        lines.append(f"| {g} | {u['n']}/{u['eligible']} | {points(u['comparator_score'])} | {points(v['comparator_score'])} | {points(u['method_score'])} |")
    lines+=['','绝对距离 C1 与面积 B2 的逐题得分直接引用 routed_confirm_q3_v1。'+
            '第一批的看图→路由分别为'+
            '、'.join(f"{points(sc['imported_tasks'][1][t]['comparator_score'])}→{points(sc['imported_tasks'][1][t]['method_score'])}" for t in (i.DIST,i.ROOM))+
            '；第二批分别为'+
            '、'.join(f"{points(sc['imported_tasks'][2][t]['comparator_score'])}→{points(sc['imported_tasks'][2][t]['method_score'])}" for t in (i.DIST,i.ROOM))+'。','',
            '**覆盖题比较 (e)。** 同一行的工具、方法和两个看图基线均在该方法实际覆盖的题上统计。尺寸的工具列是所选框的最长边，C3 方法列是与模型估计取几何平均后的分数。','',
            '| 批次 | 模型/方法 | 覆盖/入选 | 原工具 | 方法 | q3 看图（n） | q36 看图（n） |',
            '|---|---|---:|---:|---:|---:|---:|']
    for g in (1,2):
        for name,v in c[g].items():
            fields=[str(g),name,f"{v['covered_n']}/{v['n_all']}",points(v['tool_score']),points(v['method_score'])]
            fields.extend(f"{points(v['baselines'][m]['score'])}（{v['baselines'][m]['n']}）" for m in i.MODELS)
            lines.append('| '+' | '.join(fields)+' |')
    b=sc['cost']
    lines+=['',f"**本轮费用。** 试跑 10 格，正式 116 格。实际发出 {b['attempts']} 次，其中重试 {b['retries']} 次。"
            f"输入 {b['input_tokens']:,}、输出 {b['output_tokens']:,} tokens。按返回用量估价 ¥{b['known_cny']:.6f}，"
            f"未知预留 ¥{b['unknown_cny']:.6f}，预算占用 ¥{b['exposure_cny']:.6f}/¥6。"
            f"试跑门槛估价 ¥{sc['pilot']['projected_total_cny']:.6f}。",'',
            f"新调用终态 {sc['new_terminal_states']}。新旧留出条件共有 {sc['exclusion_count']} 条最终失败记录。"
            '依赖失败请求的配对单独排除；成功但无法解析的回答按官方评分保留。','',
            '两批的场景、抽帧方式及历史评估接触见 DISCLOSURE.md。合并分析、覆盖题比较和次要对照均按预注册报告。','',
            '## 审计文件','',
            '题号见 selection.json，规则和请求哈希见 freeze.json，评分前封存的答案见 predictions.json 和 predictions.sha256。'
            '逐题得分见 paired_scores.json，全部未舍入统计、配对 ID、费用与失败信息见 scores.json、exclusions.json 和 runtime/。','']
    return '\n'.join(lines)


def analyze():
    for name in ('predictions.json','predictions.sha256','analysis_freeze.json'):
        i.git_file_matches(OUT/name,'HEAD')
    frozen=i.read(OUT/'analysis_freeze.json')
    i.verify(frozen['sources'])
    i.require(i.sha(OUT/'predictions.json')==(OUT/'predictions.sha256').read_text().split()[0],'Prediction seal differs')
    rows=i.read(OUT/'predictions.json')
    targets=references(rows,frozen)
    past=i.ROUTES['q3']/'per_question.json'
    i.git_file_matches(past,i.BASE_COMMIT)
    i.require(i.git_blob(past)==frozen['prior_score_blob'],'Prior score blob changed')
    original={r['qid']:r for r in i.read(past) if r['task'] in (i.ROOM,i.DIST)}
    scores=score_rows(rows,targets,original)
    result=summarize(scores)
    result.update(cost=costs(),pilot=i.read(OUT/'pilot_gate.json'),exclusion_count=len(i.read(OUT/'exclusions.json')),
                  new_terminal_states=i.read(OUT/'RUN_CLOSED.json')['status'],
                  reference_rows_read=len(targets),archived_scores_reused=len(original),
                  official_scoring_commit=official.OFFICIAL_COMMIT,bootstrap_reps=1000,permutations=10000,seed=0)
    i.save(OUT/'paired_scores.json',scores)
    i.save(OUT/'scores.json',result)
    i.text(OUT/'README.md',markdown(result))
    files=['README.md','scores.json','paired_scores.json','predictions.json','analysis_freeze.json','RUN_CLOSED.json','exclusions.json']
    i.save(OUT/'RESULTS.sha256.json',{n:i.sha(OUT/n) for n in files})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('seal','score'))
    action=parser.parse_args().action
    if action=='seal':seal()
    else:analyze()
    print(action+': ok')
