#!/usr/bin/env python3
"""Explicit incomplete-run analysis after provider account denial; no model calls."""
import collections, csv, json, math
from pathlib import Path
import numpy as np
from scipy.stats import binomtest
import baseline_v1_score as s
b=s.b

def main():
    lookup={(r['scene_id'],r['qid']):r for r in b.read(b.OUT/'eval_set.json')};groups=collections.defaultdict(list)
    for p in sorted((b.OUT/'responses').glob('*.json')):
        r=b.read(p)
        if r['status']!='ok':continue
        r.update(lookup[r['scene_id'],r['qid']]);r['strict_em']=b.run.score_answer(r['answer'],r['ref_captions'])['normalized_em'];r['EM1'],r['EM1_refined']=s.answer_match(s.official_clean(r['answer']),r['ref_captions'])
        if r['question_type']=='计数':r['count_v2']=s.score_count(r['answer'],r['ref_captions'])
        groups[r['config']].append(r)
    m=s.LocalMeteor();summary={};csvrows=[]
    try:
        for c,rows in sorted(groups.items()):
            point=s.quiet_score(rows,m);point['strict_em']=float(np.mean([r['strict_em'] for r in rows]));ct=[r for r in rows if r['question_type']=='计数']
            if ct:point['count_v2']=float(np.mean([r['count_v2']['correct'] for r in ct]))
            ci=s.boot(rows,m,point,c);types={}
            for t in sorted({r['question_type'] for r in rows}):
                tr=[r for r in rows if r['question_type']==t];v=s.quiet_score(tr,m);v['strict_em']=float(np.mean([r['strict_em'] for r in tr]))
                if t=='计数':v['count_v2']=float(np.mean([r['count_v2']['correct'] for r in tr]))
                types[t]=dict(n=len(tr),metrics=v)
                for k,value in v.items():csvrows.append(dict(config=c,type=t,n=len(tr),metric=k,value=value,ci_low='',ci_high='',status='incomplete_successful_responses_only'))
            summary[c]=dict(planned_n=500,n=len(rows),metrics=point,ci95=ci,by_type=types,status='incomplete')
            for k,value in point.items():csvrows.append(dict(config=c,type='总体' if k!='count_v2' else '计数总体',n=len(rows) if k!='count_v2' else len(ct),metric=k,value=value,ci_low=ci[k][0],ci_high=ci[k][1],status='incomplete_successful_responses_only'))
            b.write(b.OUT/f'scores_{c}.json',dict(status='incomplete',summary=summary[c],rows=rows))
    finally:m.close()
    b.write(b.OUT/'metrics.json',dict(status='incomplete',configs=summary))
    with (b.OUT/'metrics.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(csvrows[0]));w.writeheader();w.writerows(csvrows)
    A={(r['scene_id'],r['qid']):r for r in groups['A']};P={(r['scene_id'],r['qid']):r for r in groups['P']};pairs=[dict(scene_id=k[0],qid=k[1],question_type=A[k]['question_type'],A=A[k]['strict_em'],P=P[k]['strict_em'],delta=P[k]['strict_em']-A[k]['strict_em']) for k in sorted(A.keys()&P.keys())];cc=collections.Counter((r['A'],r['P']) for r in pairs);n01,n10=cc[0,1],cc[1,0]
    rng=np.random.default_rng(0);delta=np.array([r['delta'] for r in pairs]);pc=dict(status='incomplete',n=len(pairs),both_correct=cc[1,1],A_only_correct=n10,P_only_correct=n01,both_wrong=cc[0,0],mcnemar_exact_two_sided_p=float(binomtest(n01,n01+n10,.5).pvalue) if n01+n10 else 1.,delta=float(delta.mean()),delta_ci95=s.ci(delta[rng.integers(0,len(delta),size=(1000,len(delta)))].mean(axis=1)),by_type={t:dict(n=sum(r['question_type']==t for r in pairs),A=sum(r['A'] for r in pairs if r['question_type']==t),P=sum(r['P'] for r in pairs if r['question_type']==t)) for t in sorted({r['question_type'] for r in pairs})})
    b.write(b.OUT/'paired_comparison.json',dict(summary=pc,rows=pairs));b.write(b.OUT/'repeat_comparison.json',dict(status='not_run',n=0,noise_level='未知',reason='account blocked before A_repeat phase'))
    attempts=[b.read(p) for p in (b.OUT/'attempts').glob('*.json')];costs=collections.defaultdict(lambda:dict(attempts=0,input_tokens=0,output_tokens=0,latency_seconds=0.,nominal_cost_cny=0.,unknown_usage=0));failures=[]
    for a in attempts:
        v=costs[a['config']];v['attempts']+=1;v['latency_seconds']+=a['latency_seconds'];u=a.get('usage')
        if a['status']!='ok':failures.append(a)
        if not u:v['unknown_usage']+=1;continue
        ip=u.get('prompt_tokens',0);op=u.get('completion_tokens',0);tier=1 if ip<=32768 else 1.5 if ip<=131072 else 3;v['input_tokens']+=ip;v['output_tokens']+=op;v['nominal_cost_cny']+=(ip+10*op)*tier/1e6
    total=sum(v['nominal_cost_cny'] for v in costs.values());b.write(b.OUT/'actual_usage.json',dict(by_config=costs,total_nominal_cost_cny=total,actual_billing='未知',failed_or_interrupted_request_billing='未知'))
    b.write(b.OUT/'transport_failures.json',failures)
    s.packet(groups['P']);hp=b.read(b.OUT/'human_review/selection.json');hp.update(population_status='P returned-success strict-EM failures in incomplete run',not_full_500=True);b.write(b.OUT/'human_review/selection.json',hp)
    status=b.read(b.OUT/'interruption.json');overall=[];typetable=[]
    for c,v in summary.items():
        lo,hi=v['ci95']['strict_em'];overall.append([c,v['n'],500,f"{v['metrics']['strict_em']*100:.2f}%",f'{lo*100:.2f}–{hi*100:.2f}%',f"{v['metrics']['EM1']*100:.2f}%"])
        for t,st in v['by_type'].items():typetable.append([c,t,st['n'],f"{st['metrics']['strict_em']*100:.2f}%"])
    head=s.table(overall,['配置','成功响应n','计划n','严格EM','95%题级CI','官方EM@1'])
    body='# Baseline v1：未完成，账户访问中断\n\n**尚未建立完整500题基线，也未完成100题重复运行。以下只描述已返回的成功响应，不能代替原定评测结果。**\n\n'+head+'\n'+s.table(typetable,['配置','前缀题型','成功n','严格EM'])
    body+='\n总体全套指标（strict EM、官方EM@1/refined EM、BLEU1–4、METEOR、ROUGE-L、CIDEr、计数v2）的数值及95%区间、分题型值见metrics.csv/json。1000次题级有放回抽样、种子0；语料指标在重抽样语料上重新计算。计数v2区间只重抽计数题。区间仅针对当前成功样本，未补偿链路中断/缺失，也不是场景聚类区间。\n\n'
    body+=f"有效A/P配对只有{pc['n']}题。配对总体和分题型差异只用这批交集，不从两个不同成功子集的总体均值直接推断提升。McNemar双侧精确p={pc['mcnemar_exact_two_sided_p']:.6g}；P−A={pc['delta']*100:.2f}pp，95%配对bootstrap区间[{pc['delta_ci95'][0]*100:.2f}, {pc['delta_ci95'][1]*100:.2f}]。\n\n"+s.table([['A正确',cc[1,1],cc[1,0]],['A错误',cc[0,1],cc[0,0]]],['','P正确','P错误'])+'\n'+s.table([[t,v['n'],v['A'],v['P'],f"{(v['P']-v['A'])/v['n']*100:.2f}"] for t,v in pc['by_type'].items()],['题型','有效配对n','A正确','P正确','差pp'])
    body+='\n重复运行：0/100成功，尚未进入该阶段。答案变化率、两次EM差和单次运行噪声水平均为**未知**。不能从temperature=0推断确定性。\n\n'
    body+='论文对照（×100，当前部分样本）：\n\n'+s.table([[c,f"{summary[c]['metrics']['EM1']*100:.2f}",f"{summary[c]['metrics']['Bleu_4']*100:.2f}",f"{summary[c]['metrics']['METEOR']*100:.2f}",f"{summary[c]['metrics']['ROUGE_L']*100:.2f}",f"{summary[c]['metrics']['CIDEr']*100:.2f}"] for c in ['A','P']]+[['论文GPT-4o+GPT4Scene zero-shot','未知','未知','未知','37.7','未知'],['论文Qwen2-VL-7B微调HDM','28.2','15.5','18.9','46.5','96.3']],['设置','EM@1','BLEU4','METEOR','ROUGE-L','CIDEr'])
    body+=f"\nP部分结果相对论文GPT-4o zero-shot ROUGE数值差{summary['P']['metrics']['ROUGE_L']*100-37.7:.2f}；相对微调HDM EM差{summary['P']['metrics']['EM1']*100-28.2:.2f}pp。模型/训练/样本/输入/后处理不同，不能将其解释为方法效果。[论文表2/12](https://arxiv.org/html/2501.01428v4)及paper_reference.md列全部设置；P是32帧长边512+BEV独立图片、未微调API模型，闭源论文zero-shot是8帧拼图。\n\n"
    body+='链路与成本：\n\n'+s.table([[c,v['attempts'],v['input_tokens'],v['output_tokens'],f"{v['latency_seconds']/v['attempts']:.3f}",f"{v['nominal_cost_cny']:.6f}",v['unknown_usage']] for c,v in costs.items()],['配置','已记录尝试','输入token','输出token','平均请求秒','已知usage标价元','usage缺失次数'])
    body+=f"\n已知usage未缓存标价合计¥{total:.6f}；实际扣费、无usage失败/中断请求账单均**未知**。存在{status['terminal_transport_failures']}个终态链路失败单元、{status['constructed_without_terminal']}个已构造但终态未落盘单元、{status['not_constructed']}个未开始单元，分别单列，不作模型错误。中断时12个单元的最后请求是否被服务端处理/计费无法确认，interrupted_cells.json明确保留这一缺口。\n\n"
    body+='官方返回400 Arrearage和403 AccessDenied.Unpurchased。依据[阿里云错误码文档](https://help.aliyun.com/zh/model-studio/error-code)，前者涉及Key所属账号欠费/余额或账号异常，后者涉及服务开通资格；本地日志不足以判断控制台的具体状态。已终止后续调用，未替换模型、Key、端点或样本。\n\n'
    body+='人工复核：human_review/从本次已返回P严格EM失败中分层抽60条、种子0；不是完整500题失败总体。全部人工标签留空，逐条附问题、参考答案、完整模型输出及33张实际输入路径。\n\n缺失：A/P各500题的完整结果、100题重复运行及噪声、人工错误标签、服务端固定模型版本/GPU/显存、实际账单。无本地训练。抽样清单、图像、模型参数和所有原始成功/失败记录均保留，已有文件未修改。\n'
    b.md('report.md',body)
    short='# Baseline v1：未完成\n\n**API账号中断，尚无完整500题基线。** 固定500题/47场景与100题重复清单、图像和哈希已完成；dry run预估¥4.27，保守¥13.52，均低于30元。\n\n'+head+'\n'+s.table([[t,summary['A']['by_type'].get(t,{}).get('n',0),f"{summary['A']['by_type'][t]['metrics']['strict_em']*100:.1f}%",summary['P']['by_type'].get(t,{}).get('n',0),f"{summary['P']['by_type'][t]['metrics']['strict_em']*100:.1f}%"] for t in sorted(summary['A']['by_type'])],['题型','A成功n','A严格EM','P成功n','P严格EM'])
    short+=f"\n以上为各自成功子集，不能直接相减判断提升。有效配对{pc['n']}题：P−A={pc['delta']*100:.2f}pp（95%CI {pc['delta_ci95'][0]*100:.2f}至{pc['delta_ci95'][1]*100:.2f}），McNemar p={pc['mcnemar_exact_two_sided_p']:.4g}。重复0/100，噪声水平**未知**。\n\nP部分ROUGE-L×100={summary['P']['metrics']['ROUGE_L']*100:.2f}，论文GPT-4o zero-shot为37.7；模型/样本/输入不同。已知usage标价约¥{total:.4f}，实际扣费未知。400 Arrearage及403 AccessDenied.Unpurchased阻止继续；{status['terminal_transport_failures']}个终态失败、{status['constructed_without_terminal']}个终态未落盘、{status['not_constructed']}个未开始单元，均未当作模型答错。\n\n完整A/P结果、重复噪声、人工标签和实际账单仍缺失。全指标/CI见report.md、metrics.csv；60条人工复核包标签为空，抽样总体为已返回P失败子集。\n"
    b.md('README.md',short);b.check();print('partial reports complete',flush=True)
if __name__=='__main__':main()
