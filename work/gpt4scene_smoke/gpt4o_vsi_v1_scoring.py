"""GPT-4o VSI calibration and evaluation. Only score_* opens scoped reference columns."""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
import os
import re
import tempfile
from statistics import mean

import vsi_v1_scoring as vsi
from vsi_v1_analysis import inference
import routed_confirm_kimi_v1_calibration as calibration_v1
import routed_confirm_kimi_v1_confirmation as confirm_v1
import routed_confirm_kimi_v1_revised as parsers
import routed_confirm_v1 as router


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / 'results'
OUT = RESULTS / 'gpt4o_vsi_v1'
MODEL = 'gpt-4o-2024-08-06'
TASKS = (router.DIST, router.ROOM, router.SIZE)
NAMES = {None:'合计', router.DIST:'绝对距离', router.ROOM:'房间面积', router.SIZE:'物体尺寸'}
# Includes natural-language abstentions and the Chat Completions explicit refusal field.
ABSTENTION = re.compile(
    r"^\s*(?:(?:i(?:'m| am) (?:sorry|unable)|sorry|unknown|undeterminable|"
    r"(?:i (?:do not|don['’]t) know|i(?:['’]m| am) (?:not sure|uncertain)|unable to determine|"
    r"not (?:possible|enough information) to determine)|(?:it is |it's )?(?:impossible|unclear)|"
    r"(?:i |we |the (?:answer|size|distance) )?"
    r"(?:cannot|can['’]t|could not|couldn['’]t|am unable to|cannot be|"
    r"(?:cannot|could not) be)|(?:not enough|insufficient) (?:information|evidence))\b)",
    re.IGNORECASE)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data, *, mutable=False):
    if not isinstance(data, str):
        data = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n'
    blob = data.encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == blob:
        return
    if path.exists() and not mutable:
        raise ValueError(f'Previously sealed artifact differs: {path.name}')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(blob)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        if mutable:
            os.replace(tmp.name, path)
        else:
            os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def freeze(path, data):
    write(path, data)
    write(path.with_suffix('.sha256'), f'{digest(path)}  {path.name}\n')
    return path


def published(path):
    sidecar = path.with_suffix('.sha256')
    if sidecar.read_text().split() != [digest(path), path.name]:
        raise ValueError(f'SHA256 differs for {path.name}')
    for artifact in (path, sidecar):
        for rev in ('HEAD','origin/main'):
            parsers.committed(artifact, rev)
    return read(path)


def parsed(text, task, protocol, options=None):
    if protocol not in ('original','numeric'):
        raise ValueError('Unrecognized protocol')
    if vsi.is_mc(task):
        return vsi.parsed_answer(text or '', task, options or ['A.', 'B.', 'C.', 'D.'])
    return parsers.parsed(text or '', task, original=(protocol == 'original'))


def options_for(cell):
    if not vsi.is_mc(cell['question_type']):
        return []
    if cell.get('options'):
        return cell['options']
    block = cell['prompt'].split('\nOptions:\n', 1)[1].split("\nAnswer with the option's letter", 1)[0]
    return block.splitlines()


def refusal(response):
    return bool(response.get('refusal') or response.get('finish_reason') == 'content_filter'
                or ABSTENTION.match(response.get('answer') or ''))


def observations(cells, responses, protocol):
    modes = [protocol] if protocol == 'original' else [protocol,'original']
    rows = []
    seen = set()
    for cell in cells:
        name = cell['cell_id']
        if name in seen:
            raise ValueError('Repeated cell in seal')
        seen.add(name)
        response = responses[name]
        if response['status'] not in ('ok','transport_failure'):
            raise ValueError(f'Unterminated or unexpected status for {name}')
        if response.get('cell_id',name) != name:
            raise ValueError('Cached cell identity differs')
        ok = response['status'] == 'ok'
        refused = ok and refusal(response)
        text = response.get('answer') or ''
        numbers = {m: parsed(text,cell['question_type'],m,options_for(cell)) if ok and not refused else None
                   for m in modes}
        rows.append({**{k:cell[k] for k in ('qid','split','scene_id','arm','cell_id','question_type')},
                     'answer':text,'status':response['status'],'parsed':numbers,'refused':refused,
                     'truncated':response.get('finish_reason')=='length','model':response.get('model'),
                     'system_fingerprint':response.get('system_fingerprint')})
    return rows


def group_questions(rows):
    grouped = defaultdict(dict)
    for row in rows:
        group = grouped[(row['split'],row['qid'])]
        if row['arm'] in group:
            raise ValueError('Duplicate question and arm')
        if group:
            prior = next(iter(group.values()))
            if (row['scene_id'],row['question_type']) != (prior['scene_id'],prior['question_type']):
                raise ValueError('Paired condition identity mismatch')
        group[row['arm']] = row
    return grouped


def prepare_a(rows, calibration, pools):
    result = []
    for (split,qid), arms in sorted(group_questions(rows).items()):
        base = arms['R']
        task = base['question_type']
        enabled = calibration['enable_size_list']
        group = {'h1':1,'h2':2}[split]
        outputs = {}
        metric = task in TASKS
        pool = pools[str(qid)] if metric else None
        trace = {}
        for mode, value in base['parsed'].items():
            arm = {}
            if base['status'] == 'ok':
                baseline = '' if value is None else str(value)
                arm['R'] = baseline
                if metric:
                    list_answer = None
                    if enabled and task == router.SIZE:
                        listed = arms['RL']
                        if listed['status']=='ok':
                            listed_value = listed['parsed'][mode]
                            list_answer = '' if listed_value is None else str(listed_value)
                    arm, trace[mode] = confirm_v1.route(
                        task, baseline, list_answer, pool, calibration['coefficient'], enabled, True)
                else:
                    arm['route'] = baseline
            outputs[mode] = arm
        covered = None
        if task==router.DIST:
            covered = pool['mode'] in ('multiple','unique')
        elif task==router.ROOM:
            covered = pool['unique']['covered']
        result.append(dict(qid=qid,scene_id=base['scene_id'],question_type=task,group=group,
                           mode=pool['mode'] if metric else None,covered=covered,outputs=outputs,traces=trace))
    return result


def validate_scope(stage, rows, calibration):
    groups = group_questions(rows)
    if stage=='calibration':
        expected = {('dev',router.ROOM,'R'):14,('dev',router.SIZE,'R'):108,('dev',router.SIZE,'RL'):108}
        actual = Counter((v['split'],v['question_type'],v['arm']) for v in rows)
        valid = actual == expected and all('R' in obs for obs in groups.values()) and len(groups)==122
    elif stage=='A':
        expected = {('h1','R'):483,('h2','R'):202}
        if calibration['enable_size_list']:
            expected.update({('h1','RL'):69,('h2','RL'):76})
        valid = Counter((v['split'],v['arm']) for v in rows)==expected and len(groups)==685 and all(
            set(obs)==({'R','RL'} if calibration['enable_size_list'] and obs['R']['question_type']==router.SIZE else {'R'})
            for obs in groups.values())
    elif stage=='B':
        valid = (len(groups)==570 and all(key[0]=='dev' and set(obs)=={'R','M'} for key,obs in groups.items()))
    else:
        raise ValueError('Unknown prediction stage')
    if not valid:
        raise ValueError(f'Incomplete prediction set for {stage}')


def seal(stage, cells, responses, protocol, calibration=None):
    rows = observations(cells,responses,protocol)
    validate_scope(stage, rows, calibration)
    artifact = dict(stage=stage,protocol=protocol,rows=rows)
    if stage=='A':
        frozen = published(OUT/'calibration_values.json')
        if frozen != calibration:
            raise ValueError('Calibration differs from published values')
        source = RESULTS/'routed_confirm_v1/candidates.json'
        hashes = read(RESULTS/'routed_confirm_v1/freeze.json')['sources']
        if digest(source) != hashes[str(source)]:
            raise ValueError('Held-out tool pools differ from frozen router')
        artifact['predictions'] = prepare_a(rows,calibration,read(source))
        artifact['calibration_sha256'] = digest(OUT/'calibration_values.json')
    return freeze(OUT/f'predictions_{stage}.json',artifact)


def targets(stage, rows):
    if stage == 'A':
        spec = read(RESULTS/'routed_confirm_v1/selection.json')
        path, sha = spec['reference_path'], spec['reference_sha256']
    else:
        path = str(RESULTS/'vsi_v2/local_data/test_pruned.parquet')
        sha = read(RESULTS/'vsi_v2/selection.json')['sources'][path]
    return calibration_v1.scoped_targets(path,sha,rows)


def parse_modes(protocol):
    return ('numeric','original') if protocol == 'numeric' else ('original',)


def score_calibration():
    data = published(OUT/'predictions_calibration.json')
    rows, protocol = data['rows'],data['protocol']
    refs = targets('calibration',rows)
    modes = {}
    for mode in parse_modes(protocol):
        prepared = [dict(v,answer='' if v['parsed'][mode] is None else str(v['parsed'][mode])) for v in rows]
        modes[mode] = calibration_v1.fit(prepared, refs, original=True)
    primary = modes[protocol]
    result = dict(coefficient=primary['area']['coefficient'],enable_size_list=primary['meets_size_rule'],
                  protocol=protocol,by_parser=modes,seal_sha256=digest(OUT/'predictions_calibration.json'))
    freeze(OUT/'calibration_values.json',result)
    lines=['# GPT-4o 开发集校准','','| 解析 | 面积有效题 | 系数 | 尺寸配对数 | 看图 | 附清单 | 差值 [95% CI] |',
           '|---|---:|---:|---:|---:|---:|---|']
    for mode, detail in modes.items():
        area, size = detail['area'],detail['size']
        lines.append(table_row(mode,area['n_valid'],f"{area['coefficient']:.8f}",size['n'],points(size['baseline']),
                               points(size['listed']),effect(size)))
    lines.extend(['',f"按 {protocol} 解析结果，尺寸题{'启用' if result['enable_size_list'] else '停用'}清单。"])
    freeze(OUT/'CALIBRATION.md','\n'.join(lines)+'\n')
    return result


def aggregate(rows):
    def avg(values):
        values=list(values)
        return mean(values) if values else None
    return {'n':len(rows),'micro_score':avg(x['score'] for x in rows),'official_macro':vsi.macro_score(rows),
            'mc_accuracy':avg(x['score'] for x in rows if vsi.is_mc(x['question_type'])),
            'na_mra':avg(x['score'] for x in rows if not vsi.is_mc(x['question_type']))}


def score_a_rows(rows, refs, mode, enabled):
    measured, full = [], []
    for v in rows:
        predictions=v['outputs'][mode]
        values={key:vsi.score(text,v['question_type'],refs[v['qid']]) for key,text in predictions.items()}
        row=dict(qid=v['qid'],group=v['group'],question_type=v['question_type'],scene_id=v['scene_id'],mode=v['mode'],scores=values)
        if v['group']==1 and 'R' in values:
            full.append(dict(row,score=values['R']))
        if v['question_type'] in TASKS:
            measured.append(row)
    by_task = {t:aggregate([v for v in full if v['question_type']==t]) for t in sorted({v['question_type'] for v in rows if v['group']==1})}
    return dict(router=confirm_v1.summary(measured,enabled),baseline483=aggregate(full),
                baseline483_by_task=by_task,per_question=measured,all483=full)


def four_models(current):
    models = {'GPT-4o': current,'Kimi': read(RESULTS/'routed_confirm_kimi_v1/amended/per_question.json')['primary']}
    for model, suite in (('q3','routed_confirm_q3_v1'),('q36','routed_confirm_v1')):
        models[model] = [dict(qid=v['qid'],group=v['group'],question_type=v['task'],scene_id=v['scene'],scores=v['scores'])
                         for v in read(RESULTS/suite/'per_question.json')]
    index={name:{(x['group'],x['qid']):x for x in data} for name,data in models.items()}
    scope=index['GPT-4o']
    if any(m.keys()!=scope.keys() for m in index.values()):
        raise ValueError('Held-out cross-model question IDs differ')
    for key in scope:
        if len({(m[key]['question_type'],m[key]['scene_id']) for m in index.values()})!=1:
            raise ValueError('Held-out cross-model identities differ')
    table=[]
    for group in (1,2):
        for task in (None,*TASKS):
            keys=sorted(k for k,v in scope.items() if k[0]==group and (not task or v['question_type']==task)
                        and all({'R','route'}<=m[k]['scores'].keys() for m in index.values()))
            values={}
            for name,m in index.items():
                a=[m[k]['scores'] for k in keys]
                values[name]=dict(R=mean(v['R'] for v in a),route=mean(v['route'] for v in a),
                                  gain=mean(v['route']-v['R'] for v in a)) if a else dict(R=None,route=None,gain=None)
            table.append(dict(group=group,task=task,n=len(keys),paired_ids=[k[1] for k in keys],models=values))
    return table


def diagnostics(rows,protocol):
    def summarize(selected):
        received=[v for v in selected if v['status']=='ok']
        return dict(planned=len(selected), received=len(received), refused=sum(v['refused'] for v in received),
                    truncated=sum(v['truncated'] for v in received),invalid=sum(v['parsed'][protocol] is None for v in received),
                    terminal_failures=[v['cell_id'] for v in selected if v['status']!='ok'])
    return {'all':summarize(rows),'by_split_arm':{f'{s}/{a}':summarize([v for v in rows if (v['split'],v['arm'])==(s,a)])
                                                 for s,a in sorted({(v['split'],v['arm']) for v in rows})}}


def score_a():
    p=OUT/'predictions_A.json'
    data=published(p)
    calibration=published(OUT/'calibration_values.json')
    if digest(OUT/'calibration_values.json') != data['calibration_sha256']:
        raise ValueError('Sealed calibration differs')
    rows=data['predictions']
    refs=targets('A',rows)
    protocol=data['protocol']
    analyses={m:score_a_rows(rows,refs,m,calibration['enable_size_list']) for m in parse_modes(protocol)}
    previous=read(RESULTS/'vsi_metric_confirm_v1/scores.json')
    coverage=[]
    for g in (1,2):
        for task in (router.DIST,router.ROOM):
            eligible=[r for r in rows if r['group']==g and r['question_type']==task]
            coverage.append(dict(group=g,task=task,covered=sum(v['covered'] for v in eligible),n=len(eligible)))
    result=dict(protocol=protocol,calibration=calibration,by_parser=analyses,coverage=coverage,
                four_models=four_models(analyses[protocol]['per_question']),previous483=previous['baseline_all483'],
                previous483_by_task=previous['baseline_by_subtype'],diagnostics=diagnostics(data['rows'],protocol),
                prediction_sha256=digest(p))
    write(OUT/'scores_A.json',result)
    return result


def b_effect(rows, *, test):
    paired=sorted((v for v in rows if {'R','M'}<=v['scores'].keys()),key=lambda v:v['qid'])
    deltas=[v['scores']['M']-v['scores']['R'] for v in paired]
    result=inference(deltas,[v['scene_id'] for v in paired],permutations=test)
    result.update({k:mean(v['scores'][k] for v in paired) if paired else None for k in ('R','M')})
    return dict(result,paired_ids=[v['qid'] for v in paired])


def score_b_rows(observations,refs,mode):
    scored=[]
    for (_,qid),obs in sorted(group_questions(observations).items()):
        base=obs['R'];task=base['question_type']
        arms={k:vsi.score(str(v['parsed'][mode]) if v['parsed'][mode] is not None else '',task,refs[qid])
              for k,v in obs.items() if v['status']=='ok'}
        scored.append(dict(qid=qid,scene_id=base['scene_id'],question_type=task,scores=arms))
    main=b_effect(scored,test=True)
    by_task={t:b_effect([r for r in scored if r['question_type']==t],test=False) for t in sorted({r['question_type'] for r in scored})}
    by_type={name:b_effect([r for r in scored if vsi.is_mc(r['question_type'])==mc],test=False) for name,mc in [('MC',True),('NA',False)]}
    return dict(effect=main,by_task=by_task,by_type=by_type,per_question=scored)


def b_models(current):
    table={'GPT-4o':{v['qid']:v for v in current}}
    for label,suite in (('q3','vsi_v2'),('q36','vsi_v3')):
        old=read(RESULTS/suite/'paired_scores.json')
        rows={}
        for arm,code in (('R','R_G32'),('M','M_N_32')):
            for v in old[code]:
                q=v['qid']
                value=rows.setdefault(q,dict(qid=q,scene_id=v['scene_id'],scores={}))
                if value['scene_id']!=v['scene_id']:raise ValueError('B comparison scene mismatch')
                value['scores'][arm]=v['score']
        table[label]=rows
    keys=sorted(set.intersection(*(set(m) for m in table.values())))
    if any(len({m[k]['scene_id'] for m in table.values()})!=1 for k in keys):
        raise ValueError('B cross-model scene mismatch')
    keys=[k for k in keys if all({'R','M'}<=m[k]['scores'].keys() for m in table.values())]
    return {name:b_effect([m[k] for k in keys],test=False) for name,m in table.items()}


def score_b():
    p=OUT/'predictions_B.json'
    data=published(p)
    rows=data['rows'];protocol=data['protocol']
    refs=targets('B',rows)
    analyses={m:score_b_rows(rows,refs,m) for m in parse_modes(protocol)}
    result=dict(protocol=protocol,by_parser=analyses,three_models=b_models(analyses[protocol]['per_question']),
                diagnostics=diagnostics(rows,protocol),prediction_sha256=digest(p))
    write(OUT/'scores_B.json',result)
    return result


def points(n):
    return '—' if n is None else f'{n*100:.2f}'


def ci(interval):
    return '—' if interval is None else '['+', '.join(points(v) for v in interval)+']'


def effect(row):
    return points(row['difference'])+' '+ci(row['ci95'])


def table_row(*values):
    return '| '+' | '.join(str(v) for v in values)+' |'


def table(lines,columns,rows):
    alignment = ['---'] + ['---:'] * (len(columns)-1)
    lines.extend(['', table_row(*columns), table_row(*alignment)])
    lines.extend(table_row(*row) for row in rows)


def router_tables(lines, summary):
    rows=[]
    for g, group in summary['by_task'].items():
        for h, row in group.items():
            rows.append([g,NAMES[confirm_v1.TASKS[h]],f"{row['n']}/{row['eligible']}",points(row['baseline']),
                         points(row['router']),points(row['difference'])])
    table(lines,['批次','题型','配对 / 计划','看图 MRA','路由器 MRA','增益'],rows)
    rows=[]
    for h, meta in summary['pooled'].items():
        for g, group in summary['primary'].items():
            row=group[h]
            rows.append([h,g,effect(row),f"{row['p_holm']:.5f}",ci(row['scene_ci95'])])
        rows.append([h,'固定效应合并',
                     points(meta['estimate'])+' '+ci(meta['ci95']) if meta['estimable'] else '不可估','—','—'])
    table(lines,['假设','批次','增益 [题级或合并 95% CI]','Holm p','场景 95% CI'],rows)


def a_tables(lines, a):
    protocol=a['protocol']; values=a['calibration'];fit=values['by_parser'][protocol]
    lines += ['',f"开发集的面积校正系数为 {values['coefficient']:.8f}，有效面积题 {fit['area']['n_valid']}/14。"
              f"尺寸题 {fit['size']['n']}/108 对，附清单的 MRA 增益为 {effect(fit['size'])} 分。"
              f"正式尺寸题{'启用' if values['enable_size_list'] else '停用'}清单。"]
    primary=a['by_parser'][protocol]
    router_tables(lines,primary['router'])
    lines+=['','第一批全部 483 道题的看图基线。每个模型使用其收到回答的题，表内列出分母。']
    summaries={'GPT-4o':primary['baseline483'],**a['previous483']}
    table(lines,['模型','题数','逐题均分','官方按任务均分','选择题准确率','数值题 MRA'],
          [[name,row['n'],points(row['micro_score']),points(row['official_macro']['overall']),
            points(row['mc_accuracy']),points(row['na_mra'])] for name,row in summaries.items()])
    table(lines,['细分题型','GPT-4o','q3','q36'],
          [[t,points(row['micro_score']),*[points(a['previous483_by_task'][m][t]['micro_score'])
                                          for m in ('q3','q36')]] for t,row in sorted(primary['baseline483_by_task'].items())])
    lines+=['','四个模型使用每一行的共同配对题。单元格依次为看图、路由器与增益。']
    rows=[]
    for row in a['four_models']:
        entries=[row['group'],NAMES[row['task']],row['n']]
        for key in ('GPT-4o','Kimi','q3','q36'):
            m=row['models'][key]
            entries.append(' / '.join(points(m[k]) for k in ('R','route','gain')))
        rows.append(entries)
    table(lines,['批次','题型','共同题数','GPT-4o','Kimi','q3','q36'],rows)
    gpt_prompt='原始千问提示' if protocol=='original' else '数值题末尾另加一句仅输出数字的要求'
    lines+=['',f"GPT-4o 使用{gpt_prompt}。Kimi 额外要求仅输出数字，千问使用原提示。模型在不同时间运行，四模型比较为描述性结果。"]
    table(lines,['批次','距离候选','配对数','看图','C1','增益 [题级 95% CI]'],[
        [g,mode,u['n'],points(u['baseline']),points(u['router']),effect(u)]
        for g,groups in primary['router']['distance_groups'].items() for mode,u in groups.items()])
    table(lines,['批次','工具','覆盖 / 总数'],[[v['group'],NAMES[v['task']],f"{v['covered']}/{v['n']}"] for v in a['coverage']])
    if protocol=='numeric':
        lines+=['','原空格解析器敏感性分析，使用相同原始回答及已冻结的路由器参数。']
        other=a['by_parser']['original']
        router_tables(lines,other['router'])
        full=other['baseline483']
        lines.append(f"原解析器的 483 题基线逐题平均 {points(full['micro_score'])}，官方任务均分 {points(full['official_macro']['overall'])}。")


def b_tables(lines,b):
    lines.extend(['','570 道开发题的跨帧编号效应。'])
    for parser, score in b['by_parser'].items():
        h=score['effect']
        lines+=['',f"解析协议 {parser}。"]
        table(lines,['配对题数','R_G32','M_N_32','M−R [题级 95% CI]','场景 95% CI','双侧 p'],
              [[h['n'],points(h['R']),points(h['M']),effect(h),ci(h['scene_ci95']),h['p']]])
        for label,by in [('题型',score['by_task']),('作答类型',score['by_type'])]:
            table(lines,[label,'配对数','R_G32','M_N_32','增益 [题级 95% CI]','场景 95% CI'],
                  [[t,u['n'],points(u['R']),points(u['M']),effect(u),ci(u['scene_ci95'])] for t,u in by.items()])
    h=b['by_parser'][b['protocol']]['effect']
    if h['n']:
        expectation = ('正' if h['R']<.69 else '接近零或为负' if h['R']>.69 else '门槛处未指定')
        agreement = ('与正向预期一致' if h['difference']>0 else '与正向预期不一致') if h['R']<.69 else (
                    '与负向预期一致' if h['R']>.69 and h['difference']<0 else
                    '预注册未量化“接近零”，按实测差值描述')
        lines+=['',f"看图基线 {points(h['R'])} 分，方向预期为{expectation}，实测编号差值 {points(h['difference'])} 分，{agreement}。"]
    table(lines,['共同题上的模型','配对数','R_G32','M_N_32','增益 [95% CI]'],
          [[name,u['n'],points(u['R']),points(u['M']),effect(u)] for name,u in b['three_models'].items()])


def render_report(parts, run_summary):
    a=read(OUT/'scores_A.json')
    snapshot=', '.join(f'{k} ({v})' for k,v in sorted(run_summary['models'].items()))
    fingerprints=', '.join(f'{k} ({v})' for k,v in sorted(run_summary['fingerprints'].items()))
    lines=['# GPT-4o 的 VSI-Bench 看图基线、度量路由器与编号实验','',
           f"返回模型（次数）为 {snapshot}。正式采用 {a['protocol']} 协议。"
           f"返回的 system_fingerprint（次数）为 {fingerprints}。得分按 0–100 表示。"]
    a_tables(lines,a)
    sections={'A':a}
    if 'B' in parts:
        b=read(OUT/'scores_B.json')
        b_tables(lines,b)
        sections['B']=b
    elif run_summary.get('B_skip_reason'):
        lines+=['','B 部分状态为 '+run_summary['B_skip_reason']+'。']
    diagnostics_rows=[]
    cal=published(OUT/'predictions_calibration.json')
    report_diagnostics={'校准':diagnostics(cal['rows'],a['protocol'])}
    report_diagnostics.update({part:data['diagnostics'] for part,data in sections.items()})
    for part,detail in report_diagnostics.items():
        for arm,d in detail['by_split_arm'].items():
            diagnostics_rows.append([part,arm,d['received'],d['invalid'],d['truncated'],d['refused'],len(d['terminal_failures'])])
    table(lines,['部分','条件','已收到','无法解析','截断','拒答','终结链路失败'],diagnostics_rows)
    lines+=['','无法解析和拒答的回答保留并记零分。配对缺失仅由依赖的条件终结链路失败产生。'
            '拒答按 API refusal 字段、content_filter 结束原因或固定的文本拒答表达统计，各列可以重叠。']
    if 'B' in parts:
        lines.append('B 的 R 条件包含 122 个校准结果，相应的请求只收费一次。')
    lines+=['',f"全程累计 HTTP 尝试 {run_summary['attempts']}，其中重试 {run_summary['retries']}。"]
    if run_summary.get('stage_diagnostics'):
        table(lines,['阶段','已收到','无法解析','截断','拒答','链路失败'],
              [[stage,*[d[k] for k in ('received','invalid','truncated','refused','transport_failures')]]
               for stage,d in run_summary['stage_diagnostics'].items()])
    costs=run_summary['parts']
    cost_rows=[[part,f"{d['known_usd']:.6f}",f"{d['unknown_usd']:.6f}",f"{d['known_usd']+d['unknown_usd']:.6f}"]
               for part,d in costs.items()]
    known=sum(d['known_usd'] for d in costs.values()); unknown=sum(d['unknown_usd'] for d in costs.values())
    table(lines,['预算（美元）','已知用量估价','未知预留','预算占用'],
          cost_rows+[['合计',f'{known:.6f}',f'{unknown:.6f}',f'{known+unknown:.6f}']])
    report='\n'.join(lines)+'\n'
    write(OUT/('REPORT_B.md' if 'B' in parts else 'REPORT_A.md'), report)
    write(OUT/'README.md',report,mutable=True)
    return OUT/'README.md'
