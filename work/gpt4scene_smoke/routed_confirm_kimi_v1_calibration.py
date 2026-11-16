"""Score sealed development predictions, freeze calibration, then register the holdout design."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

import offline_fusion_v1 as fusion
import routed_confirm_kimi_v1_revised as r
import routed_confirm_v1 as router
import vsi_v1_analysis as stats

CAL=r.AM/'calibration_values.json'
METRICS=(router.DIST,router.ROOM,router.SIZE)


def lines_file(path,lines):
    r.put(path,('\n'.join(lines)+'\n').encode())


def closed_records(stage,*,published):
    kind='development' if stage in ('pricing','development') else 'formal'
    plan,_=r.load(kind,published=published)
    closure=r.AM/(stage+'_closed.json')
    r.verify_sidecar(closure)
    if published:
        for path in (closure,closure.with_suffix('.sha256')):
            r.committed(path,'HEAD');r.committed(path,'origin/main')
    seal=r.read(closure)
    ids=plan['pilot'] if stage=='pricing' else [c['cell_id'] for c in plan['cells']]
    r.require(set(ids)==set(seal['public_response_sha256'])==set(seal['private_response_sha256'])
              and len(ids)==seal['count'] and seal['costs']['inflight']==0,'Incomplete closure')
    cells={c['cell_id']:c for c in plan['cells']}
    result=[]
    for name in ids:
        pp=r.PRIVATE/'responses'/(name+'.json');pub=r.PUBLIC/'responses'/pp.name
        r.require(r.sha(pp)==seal['private_response_sha256'][name] and
                  r.sha(pub)==seal['public_response_sha256'][name],'Prediction changed after seal')
        row=r.read(pub);c=cells[name]
        r.require(row['private_file_sha256']==r.sha(pp) and row['cell_sha256']==c['cell_sha256']
                  and row['status'] in ('ok','transport_failure') and
                  (row['qid'],row['arm'],row['question_type'])==(c['qid'],c['arm'],c['question_type']),
                  'Response does not match frozen request')
        result.append(row)
    return result


def scoped_targets(path,expected_sha,rows):
    import pyarrow.parquet as pq
    r.require(r.sha(path)==expected_sha,'Reference source differs from the historical freeze')
    keys={row['qid']:(row['scene_id'],row['question_type']) for row in rows}
    cols=['id','scene_name','question_type','ground_truth']
    data=pq.read_table(path,columns=cols,filters=[('dataset','==','scannet'),('id','in',sorted(keys))]).to_pylist()
    r.require(len(data)==len(keys) and {v['id'] for v in data}==set(keys),'Reference scope differs')
    for row in data:
        r.require(keys[row['id']]==(row['scene_name'],row['question_type']),'Question identity differs')
    return {v['id']:v['ground_truth'] for v in data}


def mra(number,task,truth):
    return 0.0 if number is None else r.k.official.score(str(number),task,truth)


def fit(rows,targets,original=False):
    arms=defaultdict(dict)
    for row in rows:arms[row['qid']][row['arm']]=row
    train=[];paired=[];deltas=[];raw_scores=[];list_scores=[];lost=[];invalid=[]
    for qid,obs in sorted(arms.items()):
        base=obs['R'];task=base['question_type']
        for arm,rsp in obs.items():
            if rsp['status']!='ok':lost.append([qid,arm])
            elif r.parsed(rsp['answer'],task,original=original) is None:invalid.append([qid,arm])
        if task==router.ROOM:
            if base['status']=='ok':
                train.append(dict(qid=qid,target=float(targets[qid]),prediction=r.parsed(base['answer'],task,original=original)))
        else:
            listed=obs['RL']
            if base['status']!='ok' or listed['status']!='ok':continue
            a=mra(r.parsed(base['answer'],task,original=original),task,targets[qid])
            b=mra(r.parsed(listed['answer'],task,original=original),task,targets[qid])
            paired.append(qid);raw_scores.append(a);list_scores.append(b);deltas.append(b-a)
    factor=fusion.fit_coefficient(train)
    effect=stats.inference(deltas,permutations=False)
    use=bool(effect['n'] and effect['difference']>=.03 and effect['ci95'][0]>0)
    return dict(area=factor,size=dict(effect,baseline=mean(raw_scores) if paired else None,
                listed=mean(list_scores) if paired else None,paired_ids=paired),
                meets_size_rule=use,transport_failures=lost,unparseable_cells=invalid)


def fnum(n,precision=2):
    return '—' if n is None else f'{n:.{precision}f}'


def pt(n,sign=False):
    return '—' if n is None else format(n*100,'+.2f' if sign else '.2f')


def ci(x):
    return '—' if x is None else '['+', '.join(pt(i,True) for i in x)+']'


def analysis_guard():
    path=r.AM/'analysis_rules.json'
    r.verify_sidecar(path)
    for f in (path,path.with_suffix('.sha256')):
        r.committed(f,'HEAD');r.committed(f,'origin/main')
    r.FrozenGuard(r.read(path)['sources']).verify()


def freeze_analysis():
    r.require(not CAL.exists() and not (r.OUT/'PREREGISTRATION.md').exists(),'Analysis already underway')
    sources=[Path(__file__).resolve(),r.ROOT/'routed_confirm_kimi_v1_confirmation.py',
             r.ROOT/'test_routed_confirm_kimi_v1_confirmation.py',r.ROOT/'routed_confirm_kimi_v1_revised.py',
             r.ROOT/'vsi_v1_analysis.py',r.ROOT/'vsi_v1_scoring.py',r.ROOT/'vsi_metric_confirm_v2_analysis.py',
             r.ROOT/'routed_confirm_v1_inputs.py',r.ROOT/'routed_confirm_v1.py',r.ROOT/'offline_fusion_v1.py',
             r.OUT/'AMENDMENT.md',r.OUT/'DISCLOSURE.md',r.AM/'development_plan.json',r.AM/'transport_fix.json']
    for name,h in r.old.method_guard()['sources'].items():
        r.require(r.sha(r.ROOT/name)==h,'Router source differs')
    p=r.AM/'analysis_rules.json'
    r.put(p,dict(sources={str(x):r.sha(x) for x in sources},dev_targets_read=False,holdout_targets_read=False))
    r.sidecar(p)


def calibrate():
    analysis_guard()
    r.verify_sidecar(r.AM/'PILOT.json')
    r.require(r.read(r.AM/'PILOT.json')['passed'],'Revised pilot stopped')
    rows=closed_records('development',published=True)
    r.require(len(rows)==230 and len(set(v['qid'] for v in rows))==122,'Wrong development scope')
    path=r.k.DEV/'local_data/test_pruned.parquet'
    targets=scoped_targets(path,r.read(r.k.DEV/'selection.json')['sources'][str(path)],rows)
    primary=fit(rows,targets)
    sensitivity=fit(rows,targets,original=True)
    r.put(CAL,dict(primary=primary,legacy_parser=sensitivity,coefficient=primary['area']['coefficient'],
          enable_size_list=primary['meets_size_rule'],dev_questions=122,dev_cells=230,
          closure_sha256=r.sha(r.AM/'development_closed.json'),amendment_sha256=r.sha(r.OUT/'AMENDMENT.md'),
          historical_pilot_in_calibration=0,amended_pilot_in_calibration=10,holdout_questions_accessed=False))
    r.sidecar(CAL)
    lines=['# Kimi 开发集校准','', '14 道面积题各跑看图，108 道尺寸题各跑看图和同图加清单。10 个修订试跑格纳入一次。',
           '', '| 解析方式 | 面积有效题数 | 面积系数 | 尺寸配对题数 | 看图 MRA | 附清单 MRA | 差值（分） | 题级 95% CI |',
           '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,fit_result in [('任意空白（主）',primary),('原空格（敏感性）',sensitivity)]:
        a,b=fit_result['area'],fit_result['size']
        lines.append(f"| {name} | {a['n_valid']} | {a['coefficient']:.8f} | {b['n']} | {pt(b['baseline'])} | "
                     f"{pt(b['listed'])} | {pt(b['difference'],True)} | {ci(b['ci95'])} |")
    lines+=['',f"尺寸清单决定：{'启用' if primary['meets_size_rule'] else '不启用'}。选择只依据主解析。"
        '留出集敏感性分析固定这个决定和主解析的面积系数。MRA 按 0–100 报告。',
        '',f"开发集终结性链路失败 {len(primary['transport_failures'])} 格，主解析无效 {len(primary['unparseable_cells'])} 格。"]
    lines_file(r.OUT/'CALIBRATION.md',lines)
    r.sidecar(r.OUT/'CALIBRATION.md')


def preregister():
    analysis_guard();r.verify_sidecar(CAL);r.verify_sidecar(r.OUT/'CALIBRATION.md')
    for p in (CAL,CAL.with_suffix('.sha256'),r.OUT/'CALIBRATION.md',r.OUT/'CALIBRATION.sha256'):
        r.committed(p,'HEAD');r.committed(p,'origin/main')
    v=r.read(CAL);use=v['enable_size_list']
    p=r.OUT/'PREREGISTRATION.md'
    if not p.exists():
        r.require(not list((r.PRIVATE/'attempt_starts').glob('am1_holdout*.json')),'Formal attempts already started')
    lines=['# routed_confirm_kimi_v1 留出确证预注册','',
        '模型为百炼北京的 kimi-k2.5。兼容性、定价和开发校准已完成并封存。目标是在与两次千问实验逐题相同的两批留出数据上重复路由器 v1。',
        '',f"开发校准文档 SHA256 为 `{r.sha(r.OUT/'CALIBRATION.md')}`，配置 SHA256 为 `{r.sha(CAL)}`。"
        f"面积系数为 {v['coefficient']:.15g}（计算使用冻结 JSON 的完整精度），尺寸题{'启用' if use else '不启用'}附清单。",
        '', '第一批共 184 题（距离 85，面积 30，尺寸 69），使用 R_G32。第二批共 202 题（距离 96，面积 30，尺寸 76），使用 R_U32。'
        '图片字节、32 帧顺序和对应历史配置相同。文本沿用原题、清单版本 (b) 及历史提示，所有 Kimi 请求在末尾另起一行追加：','',r.SUFFIX,'',
        '关闭思考，temperature=0，top_p=1，max_tokens=256。并发 2，读取超时 300 秒，每格至多 4 次尝试。'
        '含原探测、两次试跑、未知与在途预留的总预算上限为 ¥42。预算不足时停止派发并保存现状。',
        '', '主解析在 strip 后按任意空白取首词，交由冻结的 VSI 数值解析。范围与非数字开头视为无法解析，按官方规则记 0 分，保留在分母。'
        '另以原 VSI 空格解析器计算敏感性结果，保持校准系数和清单开关固定。链路终结失败只从依赖该条件的配对中排除，公布题号。',
        '', '按模板路由：距离用 C1，以本模型的看图估计从冻结的 Mask3D 候选中选择；面积用 B2，将校正后的看图答案与凸包面积作几何平均；'
        '尺寸按已冻结的开发决定，其他题型沿用看图答案。所有基线及两种解析下的路由预测在读留出参考答案之前封存并记录 SHA256。',
        '', '每题计算官方 MRA，两批分别逐题配对平均。每批 H1（主假设）是三类题合计的路由器减看图基线，H2 是距离 C1 减基线，H3 是面积 B2 减基线。']
    lines.append('本模型启用尺寸清单。H4 是尺寸附清单减基线，每批四项一起作 Holm 校正。' if use else
                 '本模型未启用尺寸清单。尺寸沿用基线，保留在 H1 分母；每批只设 H1–H3，一起作三项 Holm 校正。')
    lines+=['', '双侧 α=0.05。每批逐题配对 bootstrap 1000 次（seed 0）给出百分位 95% CI，按题符号置换 10000 次（seed 0）求双侧 p，另报按场景聚类的 bootstrap 95% CI。'
            '对两批同名假设作逆方差加权固定效应合并，使用配对差均值的抽样方差，零方差按历史实现标为不可估。',
            '', '描述性报告三模型共同可配对题上的基线、路由器得分和增益，表下注明 Kimi 提示比千问多一句格式要求。'
            '距离按唯一匹配、多实例和无候选分列，并报告工具覆盖率。两批参考答案已有历史使用，历史千问预测来自不同时间。详见 [DISCLOSURE.md](DISCLOSURE.md)。']
    lines_file(p,lines);r.sidecar(p)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('freeze','calibrate','preregister'))
    action=cli.parse_args().action
    {'freeze':freeze_analysis,'calibrate':calibrate,'preregister':preregister}[action]()
