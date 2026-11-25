"""Read-only experiment audit. Writes only beneath this new analysis directory."""
import ast, csv, hashlib, json, math, random, re, statistics, sys, unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
PROJECT = ROOT.parent.parent
REF = PROJECT / 'work/literature_code/GPT4Scene-and-VLN-R1'

def read(p):
    return json.loads(Path(p).read_text())

def write(name, value):
    p = OUT / name
    if p.resolve().parent != OUT:
        raise ValueError('Audit output escaped analysis directory')
    if isinstance(value, str): p.write_text(value)
    else: p.write_text(json.dumps(value, ensure_ascii=False, indent=2))

def inventory():
    records = []
    for p in sorted(ROOT.rglob('*')):
        if not p.is_file() or OUT in p.parents or '__pycache__' in p.parts or p.name.startswith('.env'):
            continue
        records.append({'path':str(p.relative_to(ROOT)), 'bytes':p.stat().st_size,
                        'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    write('input_manifest.json', records)
    inventory = []
    for p in sorted((ROOT/'results').rglob('*')):
        if p.is_file():
            inventory.append({'path':str(p.relative_to(ROOT)), 'bytes':p.stat().st_size,
                              'kind': 'request' if 'requests' in p.parts else p.suffix})
    write('result_file_inventory.json', inventory)

def schema():
    for d in sorted((ROOT/'results').iterdir()):
        if not d.is_dir(): continue
        if len(sys.argv)>2 and d.name not in sys.argv[2:]: continue
        print('\nDIRECTORY', d.name)
        for name in ['plan.json','comparison.json','analysis.json','ledger.json','run_status.json','revision_status.json','replay_results.json','run_audit.json']:
            p=d/name
            if not p.exists():continue
            obj=read(p)
            print(name,'KEYS',list(obj) if isinstance(obj,dict) else f'list {len(obj)}')
            for k in ['experiment','generated_at','created_at','frozen_at','completed_at','generation','scope','summary','metrics','overall','cost','costs','rules','conditions','arms','comparisons','primary','main','totals']:
                if isinstance(obj,dict) and k in obj:
                    s=json.dumps(obj[k],ensure_ascii=False)
                    print(k,s[:2400])
            for k in ['records','rows','cases','cells','questions','results']:
                v=obj.get(k) if isinstance(obj,dict) else None
                if v and isinstance(v,(dict,list)):
                    first=next(iter(v.values())) if isinstance(v,dict) else v[0]
                    print(k,'count',len(v),'first',json.dumps(first,ensure_ascii=False)[:4200])

def facts():
    data={}
    for name in ['paired10','count_diagnostic12','object_verify15','keyframe20','evidence_integration20']:
        d=ROOT/'results'/name
        plan=read(d/'plan.json'); ledger=read(d/'ledger.json')
        c=read(d/('analysis.json' if name=='object_verify15' else 'comparison.json'))
        data[name]={'plan_keys':list(plan),'case_keys': list(next(iter(plan.get('cases',[{}])),{})) if isinstance(plan.get('cases'),list) else 'dict',
                    'ledger_count':len(ledger['records']),'ledger_status':dict(Counter(v.get('status') for v in ledger['records'].values())),
                    'date':ledger.get('created_at'),'end':ledger.get('completed_at'),
                    'generation':plan['generation'],'comparison_keys':list(c),
                    'summary':c.get('summary',c.get('arms')),
                    'first_rows': [{k:v for k,v in row.items() if k not in ['A','B','C','D','review','pipelines','usage']} for row in c.get('rows',[])[:1]],
                    'plan_conditions':plan.get('conditions'), 'protocol_deviation':c.get('protocol_deviation'),
                    'first_asset':str(plan.get('assets',{}))[:900]}
    annotations={}
    for p in (ROOT/'data/annotation').glob('*.json'):
        a=read(p)
        annotations[p.name]={'len':len(a),'type':type(a).__name__,'first':a[0] if isinstance(a,list) else next(iter(a.items())), 'scene_count':len({r.get('scene_id') for r in a}) if isinstance(a,list) else len(a)}
    data['annotations']=annotations
    p=ROOT/'results/scanqa_scene0011_00_q0/predictions.jsonl'
    data['smoke_records']=[{k:v for k,v in json.loads(l).items() if k not in ['endpoint','image_paths','prompt','usage']} for l in p.read_text().splitlines() if l.strip()]
    data['revision']=read(ROOT/'results/protocol_revision_v2/revision_status.json')
    write('audit_facts.json',data)
    print(json.dumps(data,ensure_ascii=False,indent=2))

UNKNOWN='未知'
NAMES=['paired10','count_diagnostic12','object_verify15','keyframe20','evidence_integration20']
NUMBERS='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split()
def norm(s):
    s=unicodedata.normalize('NFKC',str(s)).casefold().strip().strip(' \t\n\r.,!?;:\"\'`')
    s=re.sub(r'^(?:a|an|the)\s+','', ' '.join(s.split()))
    return re.sub(r'\b(?:[0-9]|1[0-9]|20)\b',lambda m:NUMBERS[int(m[0])],s)

def qtype(q, task='qa'):
    if task!='qa': return '对象观察'
    q=q.strip().lower()
    for p,t in [('how many','计数'),('what color','颜色'),('what colour','颜色'),('where','位置'),('which direction','方向')]:
        if q.startswith(p):return t
    if q.startswith(('what','which')):return '其他what/which'
    return '其他问句'

def hk(s):
    if not s:return UNKNOWN
    try:return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Hong_Kong')).isoformat()
    except ValueError:return UNKNOWN

def first(*args):
    return next((v for v in args if v is not None),None)

def collect():
    cells=[]; plans={}; comps={}
    annotation={str(x['qid']):x for x in read(ROOT/'data/annotation/scanqa_val.json')}
    for name in NAMES:
        d=ROOT/'results'/name; p=plans[name]=read(d/'plan.json')
        c=comps[name]=read(d/('analysis.json' if name=='object_verify15' else 'comparison.json'))
        ledger=read(d/'ledger.json')['records']
        if name=='object_verify15':
            rows=c['observations']+c['inventories']
            for row in rows:
                call=ledger[row['cell_id']]; task='object_verify' if row['kind']=='verify' else 'object_inventory'
                schema_ok=row.get('api') is not None
                cells.append({'experiment':name,'config':row['kind'],'task':task,'scene_id':row['scene_id'],
                    'qid':row.get('target_id',row['cell_id']),'question':p['questions'][row['scene_id']],
                    'raw':call.get('raw_answer',UNKNOWN),'parsed':row.get('api'),
                    'refs':row.get('reference',UNKNOWN),'correct':schema_ok,'metric':'schema_valid_rate',
                    'cell_id':row['cell_id'],'record':call,'row':row,'frames':[row['image']['path']], 'bev':[],
                    'source':str((d/'analysis.json').relative_to(ROOT)), 'reference_standard':'两份助手盲核，非人工真值',
                    'schema_only':True,'reused':False,'question_type':qtype('',task)})
            continue
        for row in c['rows']:
            if name=='count_diagnostic12':
                qid=row['qid']; original=annotation[str(qid)]; arm=row['condition']; call=ledger[row['cell_id']]
                asset=p['assets'][row['scene_id']][str(row['size'])]
                images=[asset['path']]; correct=row['exact_match']==1; answer=row.get('prediction')
                item=[(arm,call,correct,answer,images,[],row['cell_id'],original['ref_captions'],row['question'])]
            else:
                item=[]
                for arm in (['A','B'] if name=='paired10' else p['arms']):
                    score=row[arm]; cid=score.get('cell_id',row.get('case_id',f"Q{row['number']:02}")+'_'+arm) if name=='paired10' else row['case_id']+'_'+arm
                    call=ledger[cid]; qid=row['qid']
                    if name=='paired10':
                        prep=p['scenes'][row['scene_id']]; imgs=[prep['api_images']['frames']['path']]
                        bev=[prep['api_images']['bev']['path']] if arm=='B' else []
                        correct=score['normalized_em']==1; answer=score['pred']; refs=row['references']; question=row['question']
                    else:
                        imgs=[v['path'] for v in call['images']]; bev=[]; correct=score['correct']; answer=score['answer']; refs=row['reference_answers'];question=row['prompt']
                    item.append((arm,call,correct,answer,imgs,bev,cid,refs,question))
            for arm,call,correct,answer,imgs,bev,cid,refs,question in item:
                cells.append({'experiment':name,'config':arm,'task':'qa','scene_id':row['scene_id'],'qid':qid,
                    'question':question,'raw':first(call.get('raw_text'),call.get('raw_answer'),call.get('pred'),UNKNOWN),
                    'parsed':answer,'refs':refs,'correct':bool(correct),'metric':('count_match_v2' if name=='evidence_integration20' else 'strict_normalized_em_v1' if name!='count_diagnostic12' else 'resolved_count_accuracy'),
                    'cell_id':cid,'record':call,'row':row,'frames':imgs,'bev':bev,
                    'source':str((d/'comparison.json').relative_to(ROOT)), 'reference_standard':'ScanQA公开参考答案',
                    'schema_only':False,'reused':bool(call.get('reused') or call.get('new_api_attempt') is False),
                    'question_type':qtype(question)})
    return cells,plans,comps

def classify(x):
    e=x['experiment']; r=x['row']; raw=x['raw']; parsed=x['parsed']; q=x['question']
    secondary=[]; reason=''; tag='other'; confidence='低'
    if x['schema_only']:
        tag='format';reason='已有分析将整条结构化输出判为schema不合格；不是场景计数错误';confidence='高'
    elif e=='count_diagnostic12' and r.get('analysis_status')=='invalid_evidence_schema':
        tag='format';reason='冻结严格解析器拒绝证据schema/帧号格式；事后去除Frame前缀可解析但仍无完整场景计数';confidence='高'
    elif norm(parsed)=='unknown' or (parsed is None and str(raw).strip()=='UNKNOWN'):
        reason='模型按协议输出UNKNOWN/无法得到resolved_total；未知是否因为缺视角、遮挡、关系或对象识别';confidence='高（现象），低（根因）'
    elif e=='keyframe20' and r.get('case_id') in ['Q07','Q08','Q10']:
        tag='metric_artifact';reason='既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0';confidence='高（评分差异），不证明视觉解释正确'
    elif e=='paired10' and r['qid']==3435:
        tag='metric_artifact';reason='right与right side/to right of it的同义短答；历史助手复核，非人工确认';confidence='中'
    elif qtype(q)=='计数' and parsed is not None:
        tag='counting';reason='可解析数量与评分允许的参考不匹配；这是输出层错误，无法据此区分漏物体/重复/关系/范围';confidence='高（数字差异），低（根因）'
    elif e=='paired10' and r['qid'] in [64,2741]:
        tag='object_recog';reason='回答chair而参考trash can；无法区分认错类别与定位到错误参照物';confidence='中'
    elif qtype(q)=='颜色':
        reason='颜色回答brown与参考white不匹配；无法确认是否选错对象';confidence='高（答案差异），低（根因）'
    if e=='evidence_integration20' and r.get('reference_info',{}).get('conflict'):
        secondary.append('label_issue')
    if e=='keyframe20' and r.get('case_id') in ['Q02','Q03','Q04','Q05','Q13']:
        secondary.append('label_issue')
    if secondary:reason+='；公开参考存在数量分歧，真实数量未知，不据此裁定哪条参考错'
    return tag,secondary,reason,confidence

def sample_errors(cells):
    pool=[]
    for c in cells:
        if c['correct']:continue
        tag,secondary,reason,confidence=classify(c)
        rec=c['record']; row=c['row']
        if c['experiment'] in ['keyframe20','evidence_integration20']:
            sampled=[f['path'] for f in read(ROOT/'results'/c['experiment']/'inference_manifest.json')['scenes'][c['scene_id']]['frames']]
        elif c['experiment']=='paired10':
            sampled=[str(ROOT/p) for p in read(ROOT/'results/paired10/plan.json')['scenes'][c['scene_id']]['selected_original_paths'][1:]]
        elif c['experiment']=='count_diagnostic12':
            sampled=[f['path'] for f in read(ROOT/'results/count_diagnostic12/plan.json')['assets'][c['scene_id']]['originals']]
        else:sampled=c['frames']
        pool.append({'audit_id':c['experiment']+':'+c['cell_id'],'experiment':c['experiment'],'task':c['task'],
            'configuration':c['config'],'scene_id':c['scene_id'],'question_id':c['qid'],'cell_id':c['cell_id'],
            'question':c['question'],'question_type':c['question_type'],'question_type_source':'实验子任务' if c['schema_only'] else '问句前缀粗分；ScanQA无题型字段',
            'model':'qwen3-vl-plus','model_full_output':c['raw'],'parsed_answer':c['parsed'] if c['parsed'] is not None else UNKNOWN,
            'reference_answers':c['refs'],'reference_standard':c['reference_standard'],'scoring_metric':c['metric'],
            'score':0,'error_type':tag,'secondary_error_tags':secondary,'error_reason':reason,'confidence':confidence,
            'frame_image_paths':c['frames'],'sampled_original_frame_paths':sampled,'bev_image_paths':c['bev'],
            'image_path_check':all(Path(p).is_file() for p in c['frames']+c['bev']),
            'missing_view':{'status':'未知','review':VISIBILITY.get(c['scene_id'],'未知')+' 见03_visibility_review.md；未仅凭模型not_seen/UNKNOWN声明缺失视角。'},
            'finish_reason':rec.get('finish_reason',UNKNOWN),'http_status':rec.get('http_status',UNKNOWN),
            'source_file':str(ROOT/c['source']),'ledger_file':str(ROOT/'results'/c['experiment']/'ledger.json')})
    write('03_error_population.jsonl',''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in pool))
    rng=random.Random(0); strata=defaultdict(list)
    for x in sorted(pool,key=lambda x:x['audit_id']):strata[(x['task'],x['question_type'])].append(x)
    selected=[]; allocation={}
    if len(pool)<=100: selected=pool; allocation={str(k):len(v) for k,v in strata.items()}
    else:
        total=100; sizes={k:len(v) for k,v in strata.items()}; quotas={k:max(1,math.floor(total*n/len(pool))) for k,n in sizes.items()}
        while sum(quotas.values())<total:
            k=max(sizes,key=lambda k:total*sizes[k]/len(pool)-quotas[k]);quotas[k]+=1
        while sum(quotas.values())>total:
            k=max((k for k in sizes if quotas[k]>1),key=lambda k:quotas[k]-total*sizes[k]/len(pool));quotas[k]-=1
        for k in sorted(strata):
            selected+=rng.sample(strata[k],quotas[k]);allocation[str(k)]=quotas[k]
    selected=sorted(selected,key=lambda x:x['audit_id'])
    write('03_errors.jsonl',''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in selected))
    write('03_sampling.json',{'seed':0,'population_size':len(pool),'sample_size':len(selected),'unit':'真实调用的实验×条件×问题/观察，不合并同题不同条件，不含离线回放和7次HTTP403链路失败','strata':'task × question_type','allocation':allocation,'algorithm':'按层比例取floor并保证非空层至少1条，最大余数补足，层内对audit_id排序后用random.Random(0).sample；种子独立于模型生成'} )
    return pool,selected

def mdtable(header,rows):
    def clean(v):return str(UNKNOWN if v is None else v).replace('|','\\|').replace('\n',' ')
    return '| '+' | '.join(header)+' |\n| '+' | '.join(['---']*len(header))+' |\n'+''.join('| '+' | '.join(clean(v) for v in row)+' |\n' for row in rows)

def build_results(cells,plans,comps):
    rows=[]
    def add(exp,task,config,metric,value,n,source,kind='实际API实验',scoring='',correct=None,note='',question_type='全部'):
        rows.append(dict(experiment=exp,task=task,dataset='ScanQA' if task=='qa' else '自建对象观察' if task.startswith('object') else task,
             split='val' if task in ['qa','object_verify','object_inventory'] else '未知',question_type=question_type,
             configuration=config,metric=metric,value=value if value is not None else UNKNOWN,correct=correct if correct is not None else UNKNOWN,
             sample_count=n if n is not None else UNKNOWN,run_count=1 if kind in ['实际API实验','离线回放','事后诊断'] else 0,
             run_mean=value if value is not None else UNKNOWN,run_std=UNKNOWN,scoring_version=scoring or UNKNOWN,
             model='qwen3-vl-plus' if kind!='未运行' else UNKNOWN,source_kind=kind,configuration_file=str(ROOT/'results'/exp/'plan.json') if exp in plans else UNKNOWN,
             source_file=str(ROOT/source) if not str(source).startswith('/') else str(source),notes=note or '无补充说明'))
    groups=defaultdict(list)
    for c in cells:groups[(c['experiment'],c['task'],c['config'])].append(c)
    for (e,t,arm),group in groups.items():
        n=len(group); k=sum(x['correct'] for x in group);metric=group[0]['metric']
        add(e,t,arm,metric,k/n,n,group[0]['source'],scoring=metric,correct=k,note='样本子集，不是完整验证集；单次运行标准差未知')
        if t=='qa' and len({x['question_type'] for x in group})>1:
            for typ in sorted({x['question_type'] for x in group}):
                sub=[x for x in group if x['question_type']==typ];num=sum(x['correct'] for x in sub)
                add(e,t,arm,metric,num/len(sub),len(sub),group[0]['source'],scoring=metric,correct=num,question_type=typ,note='问句前缀粗分，非数据集官方题型')
    for arm,s in read(ROOT/'results/keyframe20/posthoc_reference_audit.json')['arms'].items():
        add('keyframe20','qa',arm,'posthoc_reference_numeric_match',s['accuracy'],20,'results/keyframe20/posthoc_reference_audit.json','事后诊断',correct=s['correct'],note='不可替代冻结主指标，未知视觉解释是否正确')
    for arm,s in comps['count_diagnostic12']['summary'].items():
        for metric in ['api_ok','resolved','unresolved_or_invalid','mae_resolved_only']:
            add('count_diagnostic12','qa',arm,metric,s[metric],s['n'],'results/count_diagnostic12/comparison.json',note='resolved-only MAE不可解释为全部样本平均误差')
    for arm,s in comps['count_diagnostic12']['supplemental_summary'].items():
        add('count_diagnostic12','qa',arm,'supplemental_frame_label_parse_rate',s['parsed']/s['n'],s['n'],'results/count_diagnostic12/comparison.json','事后诊断',note='仅去Frame前缀；resolved仍为0，没有正确率收益')
    obj=comps['object_verify15']['summary']
    for key,n in [('consensus_chairs_retained','consensus_chair_n'),('historic_consensus_errors_rejected','historic_consensus_error_n'),('unresolved_reference_preserved','unresolved_reference_n')]:
        add('object_verify15','object_verify','verify',key,obj[key]/obj[n],obj[n],'results/object_verify15/analysis.json',note='两份助手盲核的暂定参照；非人工GT，非总体视觉准确率',correct=obj[key])
    for k,v in obj['verification_decisions'].items():
        add('object_verify15','object_verify','verify','decision_'+k,v,12,'results/object_verify15/analysis.json',note='决定数量，不代表正确数')
    for e in ['keyframe20','evidence_integration20']:
        for arm,s in comps[e]['arms'].items():
            for metric in ['unknown','invalid_output','request_failed']:
                add(e,'qa',arm,metric,s[metric],20,f'results/{e}/comparison.json')
        for pair,s in comps[e]['paired_changes'].items():
            for m,v in s.items():
                if isinstance(v,(int,float)) and not isinstance(v,bool):add(e,'qa',pair,'paired_'+m,v,s.get('initial_correct_denominator',20) if m=='harmful_revision_rate' else 20,f'results/{e}/comparison.json')
    strata=comps['evidence_integration20']['reference_strata']
    def walk_strata(node,prefix=''):
        if not isinstance(node,dict):return
        if 'correct' in node and ('denominator' in node or 'n' in node):
            n=node.get('denominator',node.get('n'));add('evidence_integration20','qa',prefix,'reference_stratum_accuracy',node.get('accuracy',node['correct']/n if n else None),n,'results/evidence_integration20/comparison.json',correct=node['correct'],note='预先固定的参考分层')
        else:
            for k,v in node.items():walk_strata(v,prefix+'/'+k)
    for stratum,s in strata.items():
        for arm,a in s['arms'].items():
            add('evidence_integration20','qa',arm+'/'+stratum,'reference_stratum_accuracy',a['accuracy'],s['denominator'],'results/evidence_integration20/comparison.json',correct=a['correct'],note='预先固定参考分层；consistent只表示已解析数量无冲突')
    for k,v in comps['evidence_integration20']['D_declaration_audit'].items():
        if isinstance(v,(int,float)) and not isinstance(v,bool):
            add('evidence_integration20','qa','D','declaration_'+k,v,20,'results/evidence_integration20/comparison.json',note='字段/声明审计；不等于视觉真值判断')
    for rule in read(ROOT/'results/modification_acceptance/replay_results.json')['rules']:
        for stratum,s in rule['stats'].items():
            add('modification_acceptance','qa',rule['rule']['id']+'/'+stratum,'offline_replay_accuracy',s['accuracy'],s['denominator'],'results/modification_acceptance/replay_results.json','离线回放',correct=s['correct'],note='已看成绩后的开发回放；不是新增推理，不是独立泛化实验')
    # Smoke success and administrative failures stay separate.
    add('scanqa_scene0011_00_q0','qa','frames_bev_success','normalized_em',1,1,'results/scanqa_scene0011_00_q0/predictions.jsonl',correct=1,note='同一成功回答已复用到paired10/Q01_B，全局调用成本不得重复计入')
    for task,metrics in [('sqa3d',['EM','EM_refined','BLEU-4','METEOR','ROUGE-L','CIDEr']),('scanrefer',['Acc@0.25','Acc@0.5']),('multi3dref',['F1@0.25','F1@0.5']),('scan2cap',['BLEU-4@0.25','CIDEr@0.5'])]:
        for m in metrics:add('未运行',task,'上游实现',m,None,None,REF/'evaluate/configs/eval_configs.py','未运行',note='仅见上游实现/配置，无本项目预测或分数')
    for m in ['BLEU-4','METEOR','ROUGE-L','CIDEr']:
        add('未运行','ScanQA','本地API流程',m,None,None,REF/'evaluate/calculate_scores.py','未运行',note='本项目未计算这些指标')
    with (OUT/'02_results.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    write('02_all_metrics.json',rows)
    write('02_recorded_metrics.json',{e:{k:v for k,v in c.items() if k in ['summary','supplemental_summary','arms','paired_changes','reference_strata','D_declaration_audit','actual_experiment_resources','full_pipelines']} for e,c in comps.items()})
    return rows

def basic_build():
    cells,plans,comps=collect();pool,sample=sample_errors(cells);rows=build_results(cells,plans,comps)
    write('audit_cell_index.json',[{k:v for k,v in x.items() if k not in ['record','row','raw','refs']} for x in cells])
    print(json.dumps({'cells':len(cells),'unique_questions':len({(c['scene_id'],c['qid']) for c in cells if c['task']=='qa'}),
          'errors':len(pool),'sample':len(sample),'error_types':dict(Counter(x['error_type'] for x in pool)),
          'error_strata':dict(Counter(x['task']+'/'+x['question_type'] for x in pool)),'metric_rows':len(rows)},ensure_ascii=False))

def csvout(name,rows):
    with (OUT/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def function_index():
    rows=[]
    wanted={'run.py':['prepare','select_frames','make_request','parse_response','infer','normalize_answer','score_answer'],
        'fetch_sample.py':['choose_paths','select_paths','select_images'],
        'paired_experiment.py':['freeze','execute_cell','run_experiment','compare'],
        'count_diagnostic.py':['make_payload','parse_direct','aggregate_evidence','supplemental_frame_labels','freeze','send_cell'],
        'object_verify.py':['payload_for','parse_verification','parse_inventory','binding_verdict','eligibility'],
        'keyframe_assets.py':['choose_cases','choose_frames','montage'],
        'keyframe_experiment.py':['build_request','parse_output','execute_cell','execute'],
        'keyframe_analysis.py':['analyze','_score_record','record_cost','score_experiment'],
        'evidence_integration_assets.py':['choose_cases'],
        'evidence_integration_experiment.py':['request_for','freeze','execute'],
        'evidence_integration_analysis.py':['scored_record','analyse','score'],
        'count_scoring_v2.py':['parse_reference_count','reference_counts','parse_answer','score_count'],
        'integration_protocol.py':['audit_review'],
        'modification_acceptance.py':['evaluate','replay','main']}
    for filename,names in wanted.items():
        for node in ast.walk(ast.parse((ROOT/filename).read_text())):
            if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in names:
                rows.append([f'`{filename}:{node.lineno}`',f'`{node.name}`'])
    return mdtable(['关键文件及行号（相对实验根目录）','函数'],rows)

def constants(filename):
    result={}; source=(ROOT/filename).read_text()
    for n in ast.parse(source).body:
        if isinstance(n,ast.Assign):
            try:v=ast.literal_eval(n.value)
            except (ValueError,TypeError):continue
            for t in n.targets:
                if isinstance(t,ast.Name):result[t.id]=v
    return result

def prompt_report(plans):
    run_text=(ROOT/'run.py').read_text(); tree=ast.parse(run_text)
    builder=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='make_request')
    parts=['# Prompt 原文与拼接方式\n\n不含密钥或base64图像；变量占位保持原样。以下为实际调用路径的模板，不执行这些代码。\n',
           '## 单样例与paired10\n\n当前 `run.py:make_request` 原文：\n```python\n'+ast.get_source_segment(run_text,builder)+'\n```\n']
    blobs={}
    for filename,names in [('count_diagnostic.py',['BASE','DIRECT','EVIDENCE']),('object_verify.py',['BASE','VERIFY','INVENTORY']),('keyframe_experiment.py',['INITIAL_INSTRUCTION','REVIEW_INSTRUCTION']),('integration_protocol.py',['INTEGRATION_INSTRUCTION'])]:
        const=constants(filename)
        for name in names:
            v=const[name];blobs[filename+':'+name]=v
            parts.append(f'## {filename} / {name}\n\n```text\n{v}\n```\n')
    parts.append('## 动态字段\n\ncount_diagnostic 的拼接顺序是 BASE + Available frame labels + Question + DIRECT/EVIDENCE。对象核验用 BASE.format(question=...) 后接 VERIFY.format(target_id=...) 或 INVENTORY。keyframe 初答/复核在模板后接 Allowed frame IDs、Question，复核另接 Previous answer and inspection target (data) JSON。C额外图像前插入 Original Frame {frame_id} 文本。D保留同样动态上下文和图像，仅替换复核模板。实际逐请求文本可在keyframe/evidence的ledger.json中逐条找到，不以聊天界面文本重建。\n')
    write('00_prompt_templates.md','\n'.join(parts));write('00_prompt_templates.json',blobs)

def overview(plans):
    prompt_report(plans)
    gen=[]
    for e,p in plans.items():
        g=p['generation'];gen.append([e,p['model'],g.get('temperature',UNKNOWN+'（请求省略）'),g.get('top_p',UNKNOWN+'（请求省略）'),g.get('max_tokens',UNKNOWN),g.get('enable_thinking',UNKNOWN),'1/单元，无自动重试'])
    text='''# 项目与评测流程概览

审计日期：2026-11-02（Asia/Hong_Kong）。范围是当前项目的 `work/gpt4scene_smoke/`，上游 `work/literature_code/GPT4Scene-and-VLN-R1/` 只用于解释已有代码能力，其他下载的文献仓库不视为本项目实验。本文路径默认相对实验根目录。

## 实际模型与权重

- 已保存真实调用的模型均为北京API别名 **qwen3-vl-plus**；不是本地Qwen2-VL-7B。参数规模、底层基座架构、服务权重路径和精确快照版本均为**未知**。服务返回仍为同一别名，未锁定版本。
- 本地API基线没有加载微调权重。它是无任务示例的zero-shot视觉问答；B/C/D复核接收同题A的回答及检查点，属于多阶段条件推理，不是few-shot示例。
- 无本地训练记录、checkpoint、GPU推理或3D重建调用证据。旧输出的对象盲核与人工草稿不是训练数据。API模型自身的预训练/后训练数据及与ScanQA重叠情况为**未知**。
- 上游README另列Qwen2-VL-7B-Instruct和微调模型 `alexzyqi/GPT4Scene-qwen2vl_full_sft_mark_32_3D_img512`。上游eval配置的模型路径是 `models_output/GPT4Scene-qwen2vl_full_sft_mark_32_3D_img512`，infer.sh改为 `./model_outputs/${name}`。这是配置中的路径，未发现本项目从这些路径加载权重或得到评测结果的证据。

## 输入与标记来源

1. `fetch_sample.py` 从作者公开预处理ZIP按需读取JPEG，标注来自 `data/annotation/scanqa_val.json`、`sqa3d_val.json`；`selected_images_mark_3D_val_32.json` 提供143个场景的1张BEV和32张帧路径。图像目录名包含64imgs，不代表本地每场景用了64帧。
2. 单样例与paired10：从32帧列表均匀取8帧，保持长宽比缩入256×256格，4列2行并加22像素帧号栏，整体1024×556。BEV长边缩至768。A仅拼图，B在相同拼图上增加一张BEV及必要文字说明。
3. count_diagnostic12：同样8帧，比较256格与512格，分别1024×556及2048×1068；direct/evidence均不输入BEV。
4. object_verify15：每次一张1296×968原始标记帧；12次指定ID核验、3次无指定ID扫描。不输入BEV，不产生新的场景总计数。
5. keyframe20及evidence_integration20：每场景8张原始标记JPEG，A输入256格拼图。keyframe B重看同拼图，C在同拼图上追加A选择的1–2张1296×968完整原图。evidence的C/D使用相同A上下文、拼图与原图。没有增加新视角，没有BEV。原始帧和BEV都是作者已画物体编号的JPEG；本地只新增Frame栏，不运行实例分割或重画物体ID。

标记证据：上游 `evaluate/configs/eval_configs.py` 使用 `segmentor="mask3d"` 和预测实例属性；既存 `results/protocol_revision_v2/metadata_findings.txt` 记录论文采用实例mask投影的2D包围框中心放标号。因此现有来源指向 **Mask3D预测实例**，不能称为GT实例分割。对应属性文件已取得，但缺少实际JPEG标记渲染代码、逐像素mask与投影对应链；本地每个JPEG数字与预测实例的精确映射仍为**未知/未验证**。编号靠近物体不证明绑定。GT参考答案仅供评分，未送入实际推理请求。

## Prompt与生成参数

完整原文见 [00_prompt_templates.md](00_prompt_templates.md)，含单样例构造函数、direct/evidence、对象核验/扫描、初答/复核和全局整合全部模板。冻结plan记录和逐请求ledger是各轮实际设置的依据。没有把服务省略参数猜成默认0或1。

'''+mdtable(['实验','API模型','temperature','top_p','max_tokens','enable_thinking','调用策略'],gen)+'''
所有seed均未记录/请求未指定。服务温度0仍不证明完全确定性。API参数名是max_tokens；上游本地Qwen2-VL生成函数另用max_new_tokens=128，其temperature/top_p未显式设置，实际默认值未知。

检索：未启用语义检索/RAG。图像按需下载和从固定8帧中选图不是RAG。模型代码执行：未启用。Python在外部做解析、去重、评分及离线规则回放，不是VLM主动调用代码执行工具。Few-shot：未提供示例。BEV仅见最早单样例与paired10的B。没有证据表明协议修订中的预测类别旁车或人工草稿进入付费推理输入。

## 评测入口与评分

- 数据到请求：`run.prepare/select_frames` 读本地标注和图像清单，`run.make_request` 组织文本/图像；`paired_experiment.freeze`固定10题；`keyframe_assets.choose_cases/choose_frames`和`evidence_integration_assets.choose_cases`按固定SHA256顺序选新场景的How many题。
- API：`run.infer`、`count_diagnostic.send_cell`、`keyframe_experiment.execute_cell`和`evidence_integration_experiment.execute`发HTTPS请求，保存原始回答、usage、延迟、状态和请求ID。没有在本次审计运行这些函数。
- 早期EM：`run.parse_response`提取message.content；`normalize_answer`做NFKC、casefold、边缘标点、空白、开头冠词、0–20数字词规范化，`score_answer`要求规范化预测与任一规范化参考完全相等。不是作者全部官方指标。
- 计数诊断：`parse_direct`接受非负整数或0–20英语数字词，UNKNOWN为未决。`aggregate_evidence`严格解析JSON，按可读ID合并记录，只有无关键冲突且模型声称覆盖完整才给resolved_total；confirmed_count不当作总数。六条枚举均因帧号格式在冻结主解析中失败，事后兼容Frame前缀单列，不改旧分。
- keyframe：`parse_output`要求完整JSON，A含answer/selected_frame_ids/check，B/C含answer/note；整数或UNKNOWN。`keyframe_analysis._score_record/analyze`仍用旧EM，全部20题为分母，失败/阻塞/UNKNOWN计0。
- 新计数评分：`count_scoring_v2.parse_reference_count/reference_counts/parse_answer/score_count`只提取参考中一个明确非负数量（允许带名词），匹配任一可解析参考数量；不猜复数，不裁决冲突。UNKNOWN、无效输出、失败与完全不可解析参考保留在主分母并计0。`evidence_integration_analysis.analyse`评分。D的字段/声明审计不替代答案、不回退A；字段通过不等于视觉正确。
- 对象核验：`parse_verification/parse_inventory`查字段一致性，`binding_verdict/eligibility`给保留/排除/未决。参照是两份助手盲核，不是人工真值；schema通过率不是视觉准确率。

## 已评测任务与上游支持能力

本地实际仅有 **ScanQA val子集问答/计数**及其自建对象观察诊断。SQA3D val标注已下载但没有真实预测记录；ScanRefer、Multi3DRefer、Scan2Cap没有本项目运行结果。

上游 `evaluate/val_dataset.py:ValDataset/create_dataset` 和 `calculate_scores.py:calculate_scores_for_all_tags` 支持5项任务。ScanQA支持EM1/EM1_refined与BLEU-1..4/METEOR/ROUGE-L/CIDEr，SQA3D支持整体及type分组EM，ScanRefer是IoU0.25/0.50 Acc，Multi3DRefer用匈牙利匹配后的F1@0.25/0.50（不是单目标Acc），Scan2Cap按IoU阈值算caption指标。本地没有执行上游全套评分。

## 关键文件与函数索引

'''+function_index()+'''
## 可追溯范围

根项目git分支main没有commit，无法通过git log复原本地实验改动。上游克隆只保留commit `988e7f3`（Update README），不可据此为本地实验推定代码版本；各轮plan、implementation_manifest和ledger中存在源码及输入哈希。当前源码不一定等于历史调用时源码，审计以冻结文件和实际输出为准。私有.env未读取或复制。
'''
    appendix=(OUT/'00_prompt_templates.md').read_text()
    appendix=appendix.replace('# Prompt 原文与拼接方式','## 附录：Prompt原文与拼接方式',1)
    appendix=re.sub(r'^## (?!附录)', '### ', appendix, flags=re.M)
    write('00_overview.md',text+'\n'+appendix)

def status_report(cells,plans,comps):
    rows=[]
    for e in NAMES:
        group=[x for x in cells if x['experiment']==e];led=read(ROOT/'results'/e/'ledger.json')
        stamps=[r['record'].get('started_at') for r in group if r['record'].get('started_at')]
        ends=[r['record'].get('finished_at') for r in group if r['record'].get('finished_at')]
        start=hk(min(stamps)) if stamps else hk(led.get('created_at'))
        end=hk(max(ends)) if ends else UNKNOWN
        n=len({(x['scene_id'],str(x['qid'])) for x in group}); scenes=len({x['scene_id'] for x in group})
        desc={'paired10':'10题×A/B，8帧，B加BEV；19新增+1复用','count_diagnostic12':'3题×256/512格×direct/evidence；12次','object_verify15':'12个指定ID观察+3次无ID扫描；非场景问答准确率','keyframe20':'20新题/10新场景×A/B/C；60次','evidence_integration20':'另20新题/10新场景×A/C/D；60次'}[e]
        rows.append([e,start,end,desc,'子集',f'{len(group)}/{len(group)}终态；HTTP全部成功',f'`results/{e}/plan.json`、`ledger.json`、'+('`analysis.json`' if e=='object_verify15' else '`comparison.json`')])
    txt='''# 实验进度与历史

**没有任何任务的完整验证集评测结果。** ScanQA本地标注4,675题，实际仅50道不同题、23个场景。keyframe20和evidence_integration20各20题的冻结小实验已经完整结束，不等于完整验证集结束。

## 实际付费/HTTP模型实验

单样例在 `results/scanqa_scene0011_00_q0/predictions.jsonl` 保留8条请求记录：7条HTTP403、1条成功brown。前7条无模型回答，不并入能力准确率。该文件未记录每次调用日期，日期为**未知**，不能根据文件最后修改时间逐次推定；成功结果在paired10中复用，确定发生在paired10冻结之前。

下表将UTC日志换算成香港时间。日期与某些展示文字不同的地方以ISO时间为准。结束时间有逐条finished_at即取最大值，没有记录则写未知。

'''+mdtable(['实验','开始（香港时间）','结束（香港时间）','配置与规模','全量/子集','完成情况','来源'],rows)+'''
HTTP成功只说明服务返回正常。count_diagnostic的六条枚举未通过冻结格式校验；object_verify的1/12核验和3/3扫描未通过schema。它们都不是“请求没跑完”，也不代表结果可用。

## 离线开发、诊断与人工记录

'''
    revision=read(ROOT/'results/protocol_revision_v2/revision_status.json')
    replay=read(ROOT/'results/modification_acceptance/replay_results.json')
    off=[['count_diagnostic12 supplemental',hk(comps['count_diagnostic12']['protocol_deviation']['recorded_at']),'仅兼容Frame前缀，6/6证据输出变为可解析，resolved仍0；零新增调用','results/count_diagnostic12/protocol_deviation.json'],
         ['protocol_revision_v2',revision['updated_at'],'19/19固定合成分支；最新99/99离线测试；零VLM调用。真实支持登记表为空，人工仅1份草稿、0份完成记录','results/protocol_revision_v2/revision_status.json'],
         ['keyframe20事后参考诊断',UNKNOWN+'（无独立时间戳）','A/B/C数字匹配10/20、10/20、9/20；原主分7/7/6不改；零新增调用','results/keyframe20/posthoc_reference_audit.json'],
         ['evidence_integration20/development',hk(plans['evidence_integration20']['frozen_at']),'用旧keyframe20离线检查新提示/字段，不是新D在旧题的真实预测','results/evidence_integration20/development/'],
         ['modification_acceptance',hk(replay['generated_at']),'8条接受规则在已知结果的20题上事后回放，7例开发包；0新API、0新独立测试、未部署候选','results/modification_acceptance/replay_results.json']]
    txt+=mdtable(['记录','日期','实际状态','来源'],off)
    txt+='\n## 已有变化及分数记录\n\n同一批/同一指标内比较如下；跨批次或评分变化不能解释为改进。\n\n'
    hist=[['加BEV','paired10','4/10 → 3/10','0纠正、1改错，token+55.1%'],['256→512格直接计数','count_diagnostic12','0/3 → 1/3','同时是保守UNKNOWN协议；不与其他提示的旧结果直接比较'],['直接答→证据枚举','count_diagnostic12','C1 0/3、C2 0/3；C3 1/3、C4 0/3','6条枚举主解析失败，事后兼容后仍无resolved总数'],['同拼图再次检查','keyframe20','7/20 → 7/20','0纠正、0改错'],['追加原图复核','keyframe20','7/20 → 6/20','1纠正、2改错'],['原图C→全局整合D','evidence_integration20','4/20 → 7/20','共享A仍7/20；D对A4纠正4改错'],['事后接受规则','modification_acceptance','见下表','开发回放，无新增泛化证据']]
    txt+=mdtable(['变动','批次','原始分数','边界'],hist)
    txt+='\n'+mdtable(['事后回放规则','正确/20','无已解析参考冲突正确/14','纠正/改错（对A）'],[[r['rule']['name'],f"{r['stats']['all20']['correct']}/20",f"{r['stats']['consistent']['correct']}/14",f"{r['stats']['all20']['corrected']}/{r['stats']['all20']['damaged']}"] for r in replay['rules']])
    txt+='\n所有候选回放已看过模型输出与分数，不能作为盲测或新实验次数。根git没有commit可追踪，未用mtime重建虚构实验；各轮源码/数据哈希保存在冻结manifest中。论文参考模型权重及其他文献仓库的测试fixtures也没有计为本项目运行。\n'
    inventory=read(OUT/'result_file_inventory.json');ct=Counter(Path(x['path']).parts[1] for x in inventory)
    txt+='\n## 结果文件覆盖\n\n'+mdtable(['结果目录','文件数','归属'],[[d,n,'真实模型记录及派生文件' if d not in ['protocol_revision_v2','modification_acceptance'] else '离线/人工/元数据'] for d,n in sorted(ct.items())])
    txt+='\n完整目录清单、文件大小见 `result_file_inventory.json`，审计前SHA256见 `input_manifest.json`。同一回答在ledger、comparison、xlsx、报告中多份出现只算一次；不把请求JSON、图片、preflight合成输出或离线测试当新调用。\n'
    write('01_status.md',txt)

def results_report(rows,comps):
    main=[r for r in rows if r['metric'] in ['strict_normalized_em_v1','resolved_count_accuracy','count_match_v2','schema_valid_rate','normalized_em'] and r['question_type']=='全部']
    txt='''# 结果汇总

`02_results.csv` 为长表：任务×数据集×split×实验×配置×指标；`02_recorded_metrics.json`保留原报告所有聚合字段。每个固定样本/配置只见一次模型运行，因此run_count=1、均值等于观测值，运行间标准差写**未知**，不把同场景问题、不同提示或不同新题批次当作重复运行。

## 已运行主要指标

'''+mdtable(['实验','任务','配置','指标','正确或通过/样本','比例','来源'],[[r['experiment'],r['task'],r['configuration'],r['metric'],f"{r['correct']}/{r['sample_count']}",f"{100*r['value']:.2f}%",r['source_file'].replace(str(ROOT)+'/','')] for r in main])
    txt+='\n问答EM与对象级schema通过率不是同一种能力指标。对象核验15次HTTP成功，核验11/12、扫描0/3通过schema。暂定参照清楚椅子保留3/4，历史错帧排除1/2，参照未决保持4/5；参照来自助手而非人工GT，不能报告成总体视觉准确率。\n'
    txt+='\n## 事后指标与格式问题\n\n'+mdtable(['记录','A','B','C','性质'],[['keyframe20冻结严格EM','7/20','7/20','6/20','运行前已有主指标'],['keyframe20事后参考数字匹配','10/20','10/20','9/20','9个回答的格式敏感性诊断，不改主分']])
    txt+='\npaired10中两个right回答的EM为0，历史助手判断与right side/to right of it同义，但未经人工确认。count_diagnostic六条Frame前缀输出的事后兼容解析率均3/3，最终resolved数仍0。不能把格式可解析写成问答答对。\n'
    txt+='\n## evidence_integration20预定参考分层\n\n'+mdtable(['参考分层','样本数','A','C','D'],[[s,v['denominator'],*[f"{v['arms'][a]['correct']}/{v['denominator']}" for a in ['A','C','D']]] for s,v in comps['evidence_integration20']['reference_strata'].items()])
    txt+='\nconsistent仅指已解析数量无冲突；Q09/Q16仍有partial_parse。6题参考冲突不是6题标签已经判错。D字段18/20合规、2/20不合规，4条输出命中声明检查，皆不改变有效最终答案的评分。D和C都破坏了共享A原本正确的4/7题。\n'
    txt+='\n## 未计算指标与论文参考值\n\nScanQA的BLEU-4、METEOR、ROUGE-L、CIDEr没有本项目分数；SQA3D、ScanRefer、Multi3DRefer、Scan2Cap无本项目推理结果，相关数值均**未知**，不是0分。Multi3DRefer上游计算F1，不误写成Acc。\n\n本地上游README没有可逐值核对的论文性能数表，仅列模型/数据链接及使用方法；现有结果JSON也没有标作论文参考的数值。因此论文参考分数标**未知**，不引用聊天中的记忆值或另行联网补值。上游具备评分函数不代表当前项目运行过这些指标。\n'
    txt+='\n## 逐指标完整表\n\n'+mdtable(['实验','配置','题型/层','指标','值','n','证据类型'],[[r['experiment'],r['configuration'],r['question_type'],r['metric'],r['value'],r['sample_count'],r['source_kind']] for r in rows])
    write('02_results.md',txt)

def cost_report(cells,comps):
    groups=defaultdict(list)
    for c in cells:groups[(c['experiment'],c['config'])].append(c)
    rows=[]
    for (e,arm),g in groups.items():
        ins=[x['record'].get('usage',{}).get('prompt_tokens') for x in g]; outs=[x['record'].get('usage',{}).get('completion_tokens') for x in g];ts=[x['record'].get('elapsed_seconds') for x in g]
        valid=lambda a:[x for x in a if isinstance(x,(float,int))]
        ins,outs,ts=valid(ins),valid(outs),valid(ts)
        n=len(g); amount=(sum(ins)+10*sum(outs))/1e6 if len(ins)==len(outs)==n else UNKNOWN
        rows.append({'experiment':e,'configuration':arm,'task':g[0]['task'],'question_type':'计数' if e!='paired10' and g[0]['task']=='qa' else '混合' if e=='paired10' else '对象观察',
            'n':n,'mean_input_tokens':sum(ins)/len(ins) if ins else UNKNOWN,'mean_output_tokens':sum(outs)/len(outs) if outs else UNKNOWN,
            'mean_request_seconds':sum(ts)/len(ts) if ts else UNKNOWN,'sum_input_tokens':sum(ins),'sum_output_tokens':sum(outs),'sum_request_seconds':sum(ts),
            'missing_usage_records':n-min(len(ins),len(outs)),'nominal_cost_cny':amount,'reused_records':sum(x['reused'] for x in g)})
    csvout('04_cost_by_config.csv',rows)
    unique={}
    for c in cells:
        r=c['record'];key=first(r.get('response_id'),r.get('request_id'),c['experiment']+c['cell_id']);unique[key]=r
    totalin=sum(r['usage']['prompt_tokens'] for r in unique.values());totalout=sum(r['usage']['completion_tokens'] for r in unique.values());totaltime=sum(r['elapsed_seconds'] for r in unique.values())
    txt='''# 资源与成本

## 硬件与训练

实际推理在北京qwen3-vl-plus API服务端进行。服务GPU型号、数量、显存占用和峰值均**未知**。本地代码做CPU图像预处理/评分，调用日志没有客户端硬件型号、内存或GPU监控记录，不能用今天机器信息补写历史资源。未发现本项目本地训练/微调、优化器或训练checkpoint记录，训练步数和耗时**未知**，没有可确认为实际运行的训练任务。

上游提供Qwen2-VL-7B全量SFT脚本（8GPU、epoch=1、batch64、lr5e-6、bf16等），只是预设配置，不是本地训练实测。数据集规模、实际总步数、训练GPU型号和训练耗时未知。

## 每次请求平均值

以下为每配置的“单条模型响应/请求”平均，不是完整两阶段问答流程平均。paired10 B含1条历史原始调用的用量和延迟，表中不将其误作新费用。各轮目录价假设均为输入每百万1元、输出每百万10元（使用当时冻结价，不作为当前报价）。

'''+mdtable(['实验/配置','n','平均输入token','平均输出token','平均请求秒','估算元','复用'],[[r['experiment']+'/'+r['configuration'],r['n'],f"{r['mean_input_tokens']:.2f}",f"{r['mean_output_tokens']:.2f}",f"{r['mean_request_seconds']:.3f}",f"{r['nominal_cost_cny']:.6f}",r['reused_records']] for r in rows])
    txt+='\n## 完整问答流程成本\n\nA+B或A+C/A+D包含共享初答A，不能只报告第二步调用的成本。下面数值取自已有报告，不重复给实际整轮实验计费。\n\n'
    pipe=[]
    for e in ['keyframe20','evidence_integration20']:
        for name,v in comps[e]['full_pipelines'].items():
            pipe.append([e,name,v.get('api_calls'),v.get('prompt_tokens'),v.get('completion_tokens'),v.get('elapsed_seconds'),v.get('estimated_cost')])
    txt+=mdtable(['实验','完整流程','调用','输入token','输出token','请求秒之和','估算元'],pipe)
    txt+=f'\n## 去重后的全局实测\n\n成功模型响应 **{len(unique)}条**（问答152条，对象观察15条），输入token **{totalin:,}**、输出token **{totalout:,}**，请求耗时和 **{totaltime:.3f}秒**，未缓存目录价总估算 **{(totalin+10*totalout)/1e6:.6f}元**。单样例成功回答就是paired10复用条目，已按response_id去重，不能再相加。\n'
    failed=[json.loads(s) for s in (ROOT/'results/scanqa_scene0011_00_q0/predictions.jsonl').read_text().splitlines() if s.strip() and json.loads(s).get('status')!='ok']
    txt+=f'\n另外保留 **{len(failed)}次HTTP403**，累计等待 **{sum(r["elapsed_seconds"] for r in failed):.3f}秒**。其tokens和费用缺失，标为未知，不补0；因此全部HTTP尝试至少{len(unique)+len(failed)}次，不能宣称这些失败请求费用一定为零。\n'
    txt+='\n协议合成测试、人工页面、元数据核查及modification_acceptance没有新增VLM API调用。离线回放引用的A+D/A+C+D历史成本不重新叠加。实际账单、免费额度、缓存折扣、税费、本地开发/审查耗时和助手服务成本均未在日志中完整记录；目录价不等于实际扣费。耗时和不等于下载/开发墙钟时间，不能直接解释为端到端延迟。\n\n来源：各实验ledger.json的usage/elapsed_seconds、plan.json的pricing，keyframe20和evidence_integration20/comparison.json的full_pipelines。逐配置原始合计见04_cost_by_config.csv。\n'
    write('04_cost.md',txt)
    return {'successful_calls':len(unique),'failed_calls':len(failed),'input_tokens':totalin,'output_tokens':totalout,'seconds':totaltime,'nominal_cny':(totalin+10*totalout)/1e6}

VISIBILITY={
 'scene0011_00':'厨房椅子、桌子在0/1657/2033/2335等帧及BEV可见；左右范围与ID对应仍需解释，不能归因于完全没有椅子视角。',
 'scene0251_00':'椅子/桌子在880与1076可见；3、4号及重复视角存在，BEV也含候选。是否跨帧重复计数未知。',
 'scene0353_00':'2081、2554、2932含座椅/遮挡候选，BEV也有杂乱实例；编号归属与候选成员资格未获得人工完成参照。',
 'scene0377_00':'372/515等有窗口、墙上架子候选，非完全无架子视角；left-of关系范围未知。',
 'scene0357_00':'0/115/894见柜门和鞋候选；遮挡和pair计数单位不能由拼图直接裁定。',
 'scene0378_00':'1080/1320/1620见书架、1080见文件柜；层板/架子单位含糊，参考数量有分歧。',
 'scene0256_00':'桌支架与盒子在0/444/641/888等视图可见；“每侧”与整体计数语义不可由数字匹配认证。',
 'scene0300_00':'椅子与书架在0/498/1219/1496等视图可见；旧EM对2 bookshelves存在格式影响。',
 'scene0329_00':'1533可见照片集合和白板，890含墙面线索；小图清晰度及单张照片/纸页单位未知，不判missing_view。',
 'scene0314_00':'桌上显示器及办公椅在多帧出现；椅腿有遮挡，不能证明全量腿数或正确目标。',
 'scene0025_00':'0/1357/1913有桌后瓶状小物与显示器候选；瓶子细节需原图，不能将A=0当作缺失视角证明。',
 'scene0015_00':'多视角可见桌椅，目标桌、Starbucks杯和朝向关系存在定位歧义；不属于完全无椅子图像。',
 'scene0423_00':'0/219/316/438/536/658/755可见多把白色椅子与圆桌；单张裁切不等于拼图中该对象不存在。',
 'scene0095_00':'0/472/1155/1417含iMac和椅子候选；白柜在1627附近，完整成员资格与参考6/10冲突未裁决。',
 'scene0050_00':'0/590左侧见堆叠盒状候选；题目指定stool及desk/laptop未可靠定位。缺视角、术语或标注问题均无法确定。',
 'scene0144_00':'桌椅与窗口/窗帘候选在0/182/820/1002/1413可见；C=0并不能证明窗帘没输入。',
 'scene0046_00':'708/1023有地面鞋候选，多帧见扶手椅；遮挡的椅腿/鞋对数不据小图认证。',
 'scene0354_00':'多帧可见黑/红办公椅和高处电视；红backside类别与above关系的成员数未知。',
 'scene0030_00':'0、1426及其他帧见相邻墙上的绿色板面；另看0/1426原图有白墙/转角分隔线索，不能凭共享86号认定一块板。',
 'scene0343_00':'0/352/508/704/860可见多张木桌、层板/抽屉候选；目标桌和计数单位未人工确定。',
 'scene0222_00':'1548附近冰箱和多个垃圾桶候选可见；床/桌关系部分裁切，无法确认全范围是否覆盖。',
 'scene0412_00':'300/975/2326可见绿盖垃圾桶、盖孔候选；小图模糊、床/柜参照不确定，UNKNOWN不证明对象缺失。',
 'scene0207_00':'567/1387等可见白色储物架候选，但cabinet sections及shelf levels的精确目标/数量未确认。'
}

def visibility_report(pool,sample):
    rows=[]
    for scene,note in VISIBILITY.items():
        entries=[x for x in pool if x['scene_id']==scene]
        e=entries[0]['experiment'] if entries else 'paired10'
        if scene in ['scene0011_00','scene0251_00','scene0353_00']:
            source=ROOT/('results/scanqa_scene0011_00_q0/preview.jpg' if scene=='scene0011_00' else f'results/paired10/scenes/{scene}/preview.jpg')
            bev='已检查，只有paired10 B实际使用'
        else:
            e='keyframe20' if (ROOT/'results/keyframe20/assets'/scene).exists() else 'evidence_integration20'
            source=ROOT/'results'/e/'assets'/scene/'frames_256.jpg';bev='该实验未输入BEV'
        rows.append([scene,str(source.relative_to(ROOT)),bev,note,'未知，未确认缺失'])
    txt='''# 输入图像与missing_view核查

本次审计直接目视检查全部23个场景的8帧拼图，以及最初3场景的拼图+BEV预览；另看scene0030_00的0.jpg与1426.jpg完整原图。图像完整性/路径检查由audit.py完成。没有新增VLM调用，也没有运行预测分割或创建新真值。

这是助手图像检查，不是人工完成标注。它能发现“输入中明显存在相关候选”的反例，不能证明已覆盖全场景全部物体；BEV重建缺口、遮挡、目标歧义也不能随意视为不存在。计数答案与参考不符不自动说明missing_view；同样UNKNOWN、not_seen和C输入中某原图被裁切，都不证明相关物体在整个拼图里不存在。

**没有一条错误被确认为missing_view。该类别真实错误数量为未知，不能把0条已确认解释成缺视角发生率0%。** 每条错误都保留实际输入图像和原始8帧路径，便于复核。所有100条样本的missing_view字段均保留未知；不存在把模型的解释直接写成覆盖真值的情况。

'''+mdtable(['场景','已目视图像（相对实验根目录）','BEV','观察与限制','missing_view结论'],rows)
    txt+='\n## 独立对象证据的限制\n\nobject_verify15中12个指定ID观察和3次扫描的图像是上述最初3场景的单帧原图。既存两份助手盲核及metadata_findings记录ID26/ID2的绑定风险、ID23投影重叠等，人工复核完成记录为0。未把这些暂定标记绑定问题提升为新的人工真值，也未将单帧中ID缺失等同全场景对象缺失。原始推理帧与BEV没有被重画或更改。\n'
    write('03_visibility_review.md',txt)

def error_report(pool,sample,comps):
    types=['object_recog','spatial','counting','marker','missing_view','format','metric_artifact','label_issue','other']
    pc=Counter(x['error_type'] for x in pool);sc=Counter(x['error_type'] for x in sample)
    txt=f'''# 错误分析

## 总体、单位与抽样

失败总体为**{len(pool)}条条件单元**：106条ScanQA问答主指标失败，加4条对象核验/扫描schema失败。同一题在不同配置中是不同响应，不当成独立题。对象盲核意见不一致或与API不同，但无人工GT的观察不自动计为视觉失败。单样例7次HTTP403无模型回答，单列于01_status/04_cost，不并入模型能力错误池。离线回放没有新模型输出，不重复抽样。

依据已有评分文件抽取失败，没有更改旧分数。从全部已有真实结果抽样，而不是假装存在最近的完整验证集。按**任务×问题类型**分层、随机种子0、比例最大余数分配（非空层至少1条），抽100条。层内先按audit_id排序，使用Python random.Random(0).sample。完整池见03_error_population.jsonl，正式样本见03_errors.jsonl，分配与算法见03_sampling.json。

ScanQA标注没有官方问题类型字段，因此按how many/what color/where等开头词粗分，其他保留其他what/which或其他问句。paired10人工定义的color/count/spatial不伪装成官方分类。SQA3D虽有sqa_type但没有已运行样本。

## 错误标签口径

主标签互斥，用于下表比例；secondary_error_tags单列参考冲突，不加入主标签之和。counting只表示可解析数字与参考不匹配，不代表已证明漏计、重计或空间推理根因。object_recog表示类别答案与参考不符，仍可能是选错目标。other包括UNKNOWN/未决或颜色不符但原因未知。format来自已有冻结schema失败。metric_artifact包含9条已存数字格式诊断和2条未经人工确认的同义词候选，不将其直接算成新的正确率。

marker/spatial/missing_view根因缺少独立对象或关系真值时不强行标注。label_issue作为次标签只表示参考数量冲突可疑，不能确定哪条参考错误。各条均给证据说明及置信边界。

'''+mdtable(['主标签','全部失败n','全部失败占比','抽样n','抽样占比'],[[t,pc[t],f'{pc[t]/len(pool):.2%}',sc[t],f'{sc[t]/len(sample):.2%}'] for t in types])
    txt+='\n## 按问句粗分类交叉统计（完整失败池）\n\n'
    strata=sorted({x['task']+'/'+x['question_type'] for x in pool})
    txt+=mdtable(['任务/类型',*types,'合计'],[[s,*[sum(x['task']+'/'+x['question_type']==s and x['error_type']==t for x in pool) for t in types],sum(x['task']+'/'+x['question_type']==s for x in pool)] for s in strata])
    txt+='\n## 每轮失败覆盖\n\n'+mdtable(['实验','失败单元','不同失败题/观察','说明'],[[e,sum(x['experiment']==e for x in pool),len({(x['scene_id'],x['question_id']) for x in pool if x['experiment']==e}),'对象子任务只计schema失败' if e=='object_verify15' else '按该轮原始主评分，含未决'] for e in NAMES])
    metrics=[x for x in pool if x['error_type']=='metric_artifact']
    write('03_metric_artifacts.jsonl',''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in metrics))
    txt+='\n## “语义/数量匹配但被指标判错”清单（完整池，不受100条抽样限制）\n\n'+mdtable(['audit_id','原回答','参考','旧分','核查依据'],[[x['audit_id'],x['parsed_answer'],x['reference_answers'],0,x['error_reason']] for x in metrics])
    txt+='\nkeyframe的Q07有each side语义，数值匹配不保证全局/每侧解释相同；Q08含不可解析参考small；它们在此仅证明评分格式敏感。没有静默重评分、删除失败或替换原主指标。count_diagnostic的六条Frame前缀问题是格式诊断，补充解析后仍无法给完整总数，因此不冒称答对被判错。\n'
    latest=[x for x in pool if x['experiment']=='evidence_integration20']
    txt+=f'\n## 最近一次完整小实验\n\nevidence_integration20的60条回答已全部终态，但只是20题子集。42条主指标失败中，数字不匹配33条（{33/42:.2%}），UNKNOWN9条（{9/42:.2%}）。不是42道不同题。D/C均将A原本正确的4/7题改错。D字段18/20合法，Q12/Q14字段及声明检查通过仍错改答案，不能以字段合法替代视觉正确。\n'
    conflict=[x for x in pool if 'label_issue' in x['secondary_error_tags']]
    txt+=f'\n参考冲突次标签共{len(conflict)}条失败响应，覆盖{len({(x["experiment"],x["question_id"]) for x in conflict})}个实验内题目。旧keyframe20有5/20题参考数量冲突，新evidence有6/20题冲突；没有裁决正确真值。\n'
    txt+='\n## 链路失败记录\n\n7次HTTP403另完整保存在03_transport_failures.jsonl。它们没有模型输出，error_type=other，failure_scope=transport，不加入106条问答能力失败或110条抽样池。这样既保留所有失败请求，也避免把账号访问问题计为视觉能力错误。\n'
    txt+='\n## missing_view核查与不足\n\n见03_visibility_review.md，逐场景列出实际检查过的拼图/BEV与可见候选。23场景输入均已检查，但完整逐对象人工真值和对象—marker对应链仍缺失。missing_view、marker、spatial作为因果根因的真实占比均**未知**。对象级人工复核只有1份未完成草稿，不将助手盲核与模型解释写成人工结论。\n'
    write('03_error_summary.md',txt)

def transport_report():
    path=ROOT/'results/scanqa_scene0011_00_q0/predictions.jsonl'
    failures=[]
    for i,line in enumerate(path.read_text().splitlines(),1):
        r=json.loads(line)
        if r.get('status')=='ok':continue
        failures.append({'audit_id':f'smoke_http_attempt_{i}','failure_scope':'transport','error_type':'other',
          'scene_id':r['scene_id'],'question_id':r['qid'],'question':r['prompt'],
          'model_full_output':'未知（HTTP403，未取得模型回答）','parsed_answer':'未知','reference_answers':r['ref_captions'],
          'frame_image_paths':r['image_paths'][:1],'bev_image_paths':r['image_paths'][1:],
          'http_status':r['http_status'],'error':r.get('api_error','未知'),'elapsed_seconds':r['elapsed_seconds'],
          'token_usage':'未知','actual_cost':'未知','source_file':str(path),'source_line':i})
    write('03_transport_failures.jsonl',''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in failures))

def cost_by_type(cells):
    groups=defaultdict(list)
    for x in cells:groups[(x['experiment'],x['config'],x['task'],x['question_type'])].append(x['record'])
    rows=[]
    for (e,c,t,typ),group in groups.items():
        n=len(group);rows.append({'experiment':e,'configuration':c,'task':t,'question_type':typ,'n':n,
          'mean_input_tokens':sum(x['usage']['prompt_tokens'] for x in group)/n,
          'mean_output_tokens':sum(x['usage']['completion_tokens'] for x in group)/n,
          'mean_request_seconds':sum(x['elapsed_seconds'] for x in group)/n,
          'source_file':str(ROOT/'results'/e/'ledger.json')})
    csvout('04_cost_by_type.csv',rows)
    p=OUT/'04_cost.md'
    p.write_text(p.read_text()+'\n## 按问题开头词粗分的平均成本\n\n仅是问句类型，不是官方题型或学科。单次请求平均，用量仍来自原ledger，包含历史复用条目的原始用量。\n\n'+mdtable(['实验/配置','类型','n','平均输入token','平均输出token','平均秒'],[[r['experiment']+'/'+r['configuration'],r['question_type'],r['n'],f"{r['mean_input_tokens']:.2f}",f"{r['mean_output_tokens']:.2f}",f"{r['mean_request_seconds']:.3f}"] for r in rows]))

def data_report(cells):
    scan=read(ROOT/'data/annotation/scanqa_val.json'); sqa=read(ROOT/'data/annotation/sqa3d_val.json');selected=read(ROOT/'data/annotation/selected_images_mark_3D_val_32.json')
    txt='''# 数据与覆盖补充核查

本文件补充原始请求中的数据盘点。没有访问新数据源、下载训练集或加载未知pickle文件。

'''+mdtable(['数据','本地规模','split','来源/用途'],[['scanqa_val.json',f'{len(scan)}题，{len({x["scene_id"] for x in scan})}场景','val','作者GPT4Scene-Val-Annotation；问答参考'],['sqa3d_val.json',f'{len(sqa)}题，{len({x["scene_id"] for x in sqa})}场景','val','同上；未运行'],['selected_images_mark_3D_val_32.json',f'{len(selected)}场景，逐场景1BEV+32帧路径','val','作者预处理图像索引，不是已下载图像总量'],['本地JPEG',f'{len(list((ROOT/"data/images_2D").rglob("*.jpg")))}原始帧、{len(list((ROOT/"data/images_3D").rglob("*.jpg")))}BEV','val子集','标记已存在于作者JPEG；本地拼图另存results'],['训练/微调数据','未知（未发现本项目实际训练数据）','未知','上游README/脚本链接不等于本地已训练']])
    sets={e:{(x['scene_id'],x['qid']) for x in cells if x['experiment']==e and x['task']=='qa'} for e in NAMES}
    txt+='\n## 已运行集之间的重叠\n\n'+mdtable(['实验对','同scene/qid交集','场景交集'],[[a+' / '+b,len(sets[a]&sets[b]),len({s for s,q in sets[a]}&{s for s,q in sets[b]})] for a,b in [('paired10','count_diagnostic12'),('paired10','keyframe20'),('keyframe20','evidence_integration20'),('paired10','evidence_integration20')]])
    txt+='\ncount_diagnostic复用最初3道失败题，是开发诊断集；新keyframe排除3个旧场景，新evidence排除全部13个旧场景。后者的20题随后又被modification_acceptance用于已知结果的开发回放，不产生新的独立测试集。\n'
    def duplicates(seq,normalized=False):
        groups=defaultdict(list)
        for x in seq:
            q=x['prompt']; key=norm(q) if normalized else q
            groups[key].append((x['scene_id'],x['qid']))
        return {'duplicate_groups':sum(len(v)>1 for v in groups.values()),'extra_rows':sum(len(v)-1 for v in groups.values() if len(v)>1)}
    txt+='\n## 文本重复检查的可用范围\n\n训练数据未在本地发现，**训练—验证精确重复和高相似题重叠均未知**，无法从零训练文件推断没有污染；API预训练数据也未知。以下只检查本地验证集自身，不是训练泄漏结论。同一句问题在不同场景可以是合法不同问题。规范化仅NFKC/casefold/边缘标点/空白/冠词/0–20数字词，不做语义近似。\n\n'+mdtable(['数据','原文重复组/额外行','规范化重复组/额外行'],[[name,duplicates(seq),duplicates(seq,True)] for name,seq in [('ScanQA val',scan),('SQA3D val',sqa)]])
    txt+='\n上游训练数据源为README中的alexzyqi/GPT4Scene-All/ScanAlign，精确训练条数、训练split文件和权重训练过程未知。本地无ScanRefer/Multi3DRefer/Scan2Cap标注或预测可用性证据；上游配置指向annotation目录并不证明已下载。预测实例3D属性已存在于metadata核查目录，312场景是属性文件规模，不是已评测场景数。\n'
    write('05_data.md',txt)

def full_build():
    cells,plans,comps=collect(); pool,sample=sample_errors(cells);rows=build_results(cells,plans,comps)
    overview(plans);status_report(cells,plans,comps);results_report(rows,comps);resource=cost_report(cells,comps)
    visibility_report(pool,sample);error_report(pool,sample,comps);transport_report();data_report(cells);cost_by_type(cells)
    qa=[x for x in pool if x['task']=='qa'];counts=Counter(x['error_type'] for x in qa)
    readme=f'''# GPT4Scene 实验审计摘要

截至2026-11-02，仅审计本地现有记录；报告均在本analysis目录，未修改代码、配置、数据或旧结果，未运行模型、测试或重新评分旧文件。

**进度：** 实际模型为北京API别名qwen3-vl-plus，精确权重版本未知。已评测ScanQA val **50道不同题、23场景**，没有任何任务的完整验证集结果（本地ScanQA val为4,675题）。去重后共167次成功模型响应（152问答、15对象观察），另存7次403失败。没有本地训练证据。

**主要结果：** 最初10题A/B为4/10、3/10；3题计数诊断只有512格直接回答1/3，其余0/3；keyframe20严格EM A/B/C为7/20、7/20、6/20；最新evidence_integration20数量匹配A/C/D为7/20、4/20、7/20。D与A同分，C/D均破坏4/7条原本正确答案。两批20题评分不同，不能跨批比较为提升。8种接受规则只有事后离线回放结果，没有新独立测试。

**主要失分现象：** 以全部106条问答失败响应为分母（同题不同条件分列），可解析计数不匹配69条（65.1%）；other16条（15.1%，其中15条UNKNOWN/未决、1条颜色不符但原因未知）；指标格式影响11条（10.4%，9条数字/名词格式诊断、2条未人工确认的right同义候选）。另有6条格式失败、4条类别回答不符。这里是输出层分类，漏物体/跨帧重计/参照关系等因果比例未知。最近20题的42条失败为33条数量不匹配、9条UNKNOWN。

**关键缺失：** 完整验证集及其他任务预测；同配置同样本重复运行与精确模型快照；独立完成的对象/marker/视角覆盖真值（目前只有人工草稿）；冲突参考的裁决；真实账单、服务GPU/显存与训练数据。未确认missing_view不表示没有此类错误。上述能力、稳定性与根因结论需相应完整/重复评测或独立证据才能确定。

成功响应累计目录价估算约{resource['nominal_cny']:.6f}元，实际账单未知；403用量和费用缺失。原始用量与完整多阶段成本见04_cost.md。

入口：[流程](00_overview.md)、[实验进度](01_status.md)、[结果](02_results.md)、[CSV](02_results.csv)、[错误分析](03_error_summary.md)、[100条错误](03_errors.jsonl)、[成本](04_cost.md)、[数据](05_data.md)。抽样seed=0，完整失败池110条（含4条对象schema失败）另存03_error_population.jsonl。
'''
    write('README.md',readme)
    initial=read(OUT/'input_manifest.json'); changed=[];missing=[]
    for entry in initial:
        p=ROOT/entry['path']
        if not p.exists():missing.append(entry['path'])
        elif hashlib.sha256(p.read_bytes()).hexdigest()!=entry['sha256']:changed.append(entry['path'])
    validation={'existing_files_checked':len(initial),'changed_existing_files':changed,'missing_existing_files':missing,
                'outputs_only_beneath':str(OUT),'new_model_calls':0,'seed':0,'error_pool':len(pool),'error_sample':len(sample),
                'all_error_input_paths_exist':all(x['image_path_check'] for x in pool),'successful_model_responses':len(cells),
                'sample_unique_audit_ids':len({x['audit_id'] for x in sample})==len(sample),
                'error_type_sum_matches':sum(Counter(x['error_type'] for x in pool).values())==len(pool),
                'cost':resource,'limitations':'私有.env和已有__pycache__不读取/不纳入内容哈希；审计脚本不导入项目模块，不调用其入口。'}
    write('audit_validation.json',validation)
    print(json.dumps(validation,ensure_ascii=False,indent=2))

if __name__=='__main__':
    if sys.argv[1:] == ['inventory']: inventory()
    elif sys.argv[1:2] == ['schema']: schema()
    elif sys.argv[1:] == ['facts']: facts()
    elif sys.argv[1:] == ['build']: basic_build()
    elif sys.argv[1:] == ['full']: full_build()
