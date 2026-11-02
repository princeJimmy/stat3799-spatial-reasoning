#!/usr/bin/env python3
"""Offline official ScanQA scoring and paired analysis; no network or model access."""
import collections, contextlib, csv, html, io, json, math, os
from pathlib import Path
import subprocess, sys, threading
import numpy as np
from scipy.stats import binomtest
import baseline_v1 as b
from count_scoring_v2 import score_count
sys.path[:0]=[str(b.OUT/'deps'),str(b.ROOT.parent/'literature_code/GPT4Scene-and-VLN-R1/evaluate')]
from utils.eval import calc_scanqa_score
from utils.helper import clean_answer, answer_match
from pycocoevalcap.tokenizer.ptbtokenizer import PTBTokenizer
from pycocoevalcap.bleu.bleu import Bleu
from pycocoevalcap.bleu.bleu_scorer import BleuScorer
from pycocoevalcap.meteor.meteor import Meteor
from pycocoevalcap.rouge.rouge import Rouge
from pycocoevalcap.cider.cider import Cider
from pycocoevalcap.cider.cider_scorer import CiderScorer

class LocalMeteor(Meteor):
    """Same1.5 scorer, explicit data path avoids Java double-encoding Chinese/spaces."""
    def __init__(self):
        d=b.OUT/'deps/pycocoevalcap/meteor'
        self.meteor_cmd=['java','-Xmx512M','-jar',str(d/'meteor-1.5.jar'),'-','-','-stdio','-l','en','-norm','-a',str(d/'data/paraphrase-en.gz')]
        self.meteor_p=subprocess.Popen(self.meteor_cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.lock=threading.Lock()
    def close(self):
        if self.meteor_p.poll() is None:self.meteor_p.kill();self.meteor_p.wait()
    def __del__(self): self.close()
    def aggregate(self,stats):
        line='EVAL'+''.join(' ||| '+' '.join(map(str,row)) for row in stats)+'\n'
        self.meteor_p.stdin.write(line.encode());self.meteor_p.stdin.flush()
        for _ in stats:float(self.meteor_p.stdout.readline().strip())
        global_=float(self.meteor_p.stdout.readline().strip())
        return global_

def official_preds(rows):
    return [dict(scene_id=r['scene_id'],gt_id=r['obj_id'],qid=r['qid'],pred=r['answer'],ref_captions=r['ref_captions']) for r in rows]
def scorer_list(m):return [(Bleu(4),['Bleu_1','Bleu_2','Bleu_3','Bleu_4']),(m,'METEOR'),(Rouge(),'ROUGE_L'),(Cider(),'CIDEr')]
def quiet_score(rows,m):
    with contextlib.redirect_stdout(io.StringIO()):return {k.removeprefix('[scanqa] '):float(v) for k,v in calc_scanqa_score(official_preds(rows),PTBTokenizer(),scorer_list(m)).items()}
def official_clean(pred):
    if len(pred)>1:
        if pred[-1]=='.':pred=pred[:-1]
        pred=pred[0].lower()+pred[1:]
    return clean_answer(pred)
def ci(vals):return list(map(float,np.percentile(vals,[2.5,97.5])))
def boot(rows,m,point,label):
    n=len(rows);rng=np.random.default_rng(0);indices=rng.integers(0,n,size=(1000,n))
    binary={k:np.array([r[k] for r in rows],float) for k in ['strict_em','EM1','EM1_refined']}
    result={k:ci(v[indices].mean(axis=1)) for k,v in binary.items()}
    # Tokenize once, then use exact official sufficient statistics/scorers for each resample.
    pred={str(i):[{'caption':official_clean(r['answer'])}] for i,r in enumerate(rows)}
    refs={str(i):[{'caption':v.replace('\n',' ').strip()} for v in r['ref_captions']] for i,r in enumerate(rows)}
    tok=PTBTokenizer();p=tok.tokenize(pred);g=tok.tokenize(refs)
    bleu=BleuScorer(n=4);cider=CiderScorer(n=4)
    for i in range(n):bleu+=(p[str(i)][0],g[str(i)]);cider+=(p[str(i)][0],g[str(i)])
    rouge=np.array(Rouge().compute_score(g,p)[1]);stats=np.array([list(map(float,m._stat(p[str(i)][0],g[str(i)]).split())) for i in range(n)])
    aggregate=m.aggregate(stats);assert abs(aggregate-point['METEOR'])<1e-8,(aggregate,point['METEOR'])
    result['ROUGE_L']=ci(rouge[indices].mean(axis=1));samples=collections.defaultdict(list)
    # Full CIDEr IDF is recomputed within each sampled corpus, not held fixed.
    for j,idx in enumerate(indices):
        bs=BleuScorer(n=4);bs.ctest=[bleu.ctest[i] for i in idx];bs.crefs=[bleu.crefs[i] for i in idx]
        scores,_=bs.compute_score(option='closest',verbose=0)
        for k,v in enumerate(scores,1):samples[f'Bleu_{k}'].append(float(v))
        cs=CiderScorer(n=4);cs.ctest=[cider.ctest[i] for i in idx];cs.crefs=[cider.crefs[i] for i in idx]
        samples['CIDEr'].append(float(cs.compute_score()[0]));samples['METEOR'].append(m.aggregate(stats[idx]))
        if (j+1)%100==0:print('bootstrap',label,j+1,flush=True)
    result.update({k:ci(v) for k,v in samples.items()})
    counts=[r for r in rows if r['question_type']=='计数']
    if counts:
        rng=np.random.default_rng(0);v=np.array([r['count_v2']['correct'] for r in counts],float);result['count_v2']=ci(v[rng.integers(0,len(v),size=(1000,len(v)))].mean(axis=1))
    b.write(b.OUT/f'bootstrap_{label}.json',dict(seed=0,resamples=1000,n=n,unit='question',percentile_95=result,metric_samples=samples,note='BLEU corpus recomputed; CIDEr resample IDF recomputed; METEOR1.5 aggregated sufficient statistics; ROUGE arithmetic mean. Count-only CI resamples count questions. Unstratified question bootstrap as requested; not scene-cluster CI.'))
    return result
def table(rows,headers):
    return '|'+ '|'.join(headers)+'|\n|'+'|'.join('---' for _ in headers)+'|\n'+''.join('|'+ '|'.join(str(v) for v in r)+'|\n' for r in rows)
def packet(rows):
    failed=[r for r in rows if not r['strict_em']]
    n=min(60,len(failed));chosen,alloc=b.stratified(failed,n,minimum=1)
    labels=['object_recog','spatial','counting','marker','missing_view','format','metric_artifact','label_issue','other']
    entries=[]
    for i,r in enumerate(chosen,1):
        entries.append(dict(review_id=f'R{i:02d}',scene_id=r['scene_id'],qid=r['qid'],question_type=r['question_type'],question=r['prompt'],references=r['ref_captions'],model_full_output=r['answer'],parsed_answer=b.run.normalize_answer(r['answer']),input_image_paths=r['images'],raw_response_file=r['raw_response_file'],human_labels={k:'' for k in labels},primary_label='',human_notes='',reviewer='',status='pending_human_review'))
    b.write(b.OUT/'human_review/blank_template.json',entries)
    b.write(b.OUT/'human_review/selection.json',dict(seed=0,population=len(failed),selected=n,type_allocation=alloc,blank_template_sha256=b.sha(b.OUT/'human_review/blank_template.json')))
    with (b.OUT/'human_review/cases.jsonl').open('w') as f:
        for e in entries:f.write(json.dumps(e,ensure_ascii=False)+'\n')
    # Relative image links make the packet usable directly from this directory.
    parts=['<!doctype html><meta charset="utf-8"><title>P人工复核包</title><style>body{font:16px system-ui;margin:24px}article{border-bottom:2px solid #777;padding:20px 0}img{width:280px;vertical-align:top;margin:4px}pre{white-space:pre-wrap}textarea{width:95%;height:70px}</style><h1>配置P：人工复核包</h1><p>仅抽样EM失败；全部人工标签为空。观察实际输入图像后填写blank_template.json；missing_view须逐帧及BEV检查。此只读索引不保存标签。</p>']
    for r in entries:
        parts.append('<article><h2>'+r['review_id']+' '+html.escape(r['scene_id'])+' / '+str(r['qid'])+'</h2><p>'+html.escape(r['question'])+'</p><p>参考：'+html.escape(json.dumps(r['references'],ensure_ascii=False))+'</p><pre>模型：'+html.escape(r['model_full_output'])+'</pre>')
        for p in r['input_image_paths']:
            rel='../'+p.split('/baseline_v1/')[1]
            parts.append('<a href="'+html.escape(rel)+'" target="_blank"><img loading="lazy" src="'+html.escape(rel)+'"></a>')
        parts.append('<pre>人工标签（待填写）：'+html.escape(json.dumps(r['human_labels'],ensure_ascii=False))+'</pre></article>')
    (b.OUT/'human_review/review.html').write_text(''.join(parts))
def main():
    rows=b.read(b.OUT/'eval_set.json');lookup={(r['scene_id'],r['qid']):r for r in rows};configs=collections.defaultdict(list);transport=[]
    for p in sorted((b.OUT/'responses').glob('*.json')):
        r=b.read(p)
        if r['status']!='ok':transport.append(r);continue
        r.update(lookup[(r['scene_id'],r['qid'])]);r['strict_em']=b.run.score_answer(r['answer'],r['ref_captions'])['normalized_em']
        r['EM1'],r['EM1_refined']=answer_match(official_clean(r['answer']),r['ref_captions'])
        if r['question_type']=='计数':r['count_v2']=score_count(r['answer'],r['ref_captions'])
        configs[r['config']].append(r)
    b.write(b.OUT/'transport_failures.json',transport)
    allmetrics=[];summary={};m=LocalMeteor()
    for name,rr in sorted(configs.items()):
        point=quiet_score(rr,m);point['strict_em']=float(np.mean([r['strict_em'] for r in rr]));counts=[r for r in rr if r['question_type']=='计数']
        if counts:point['count_v2']=float(np.mean([r['count_v2']['correct'] for r in counts]))
        conf=boot(rr,m,point,name);groups={}
        for t in sorted({r['question_type'] for r in rr}):
            tr=[r for r in rr if r['question_type']==t];v=quiet_score(tr,m);v['strict_em']=float(np.mean([r['strict_em'] for r in tr]))
            if t=='计数':v['count_v2']=float(np.mean([r['count_v2']['correct'] for r in tr]))
            groups[t]=dict(n=len(tr),metrics=v)
            for metric,value in v.items():allmetrics.append(dict(config=name,question_type=t,n=len(tr),metric=metric,value=value,ci_low='',ci_high=''))
        for metric,value in point.items():
            low,high=conf.get(metric,['未知','未知']);allmetrics.append(dict(config=name,question_type='总体' if metric!='count_v2' else '计数总体',n=len(rr) if metric!='count_v2' else len(counts),metric=metric,value=value,ci_low=low,ci_high=high))
        summary[name]=dict(n=len(rr),metrics=point,ci95=conf,by_type=groups)
        b.write(b.OUT/f'scores_{name}.json',dict(summary=summary[name],rows=rr));print('scored',name,flush=True)
    m.close()
    b.write(b.OUT/'metrics.json',summary)
    with (b.OUT/'metrics.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['config','question_type','n','metric','value','ci_low','ci_high']);writer.writeheader();writer.writerows(allmetrics)
    A={(r['scene_id'],r['qid']):r for r in configs['A']};P={(r['scene_id'],r['qid']):r for r in configs['P']};paired=[]
    for k in sorted(A.keys()&P.keys()):paired.append(dict(scene_id=k[0],qid=k[1],question_type=A[k]['question_type'],A=A[k]['strict_em'],P=P[k]['strict_em'],delta=P[k]['strict_em']-A[k]['strict_em']))
    cells=collections.Counter((r['A'],r['P']) for r in paired);b01=cells[0,1];b10=cells[1,0]
    pairedsummary=dict(n=len(paired),both_correct=cells[1,1],A_only_correct=b10,P_only_correct=b01,both_wrong=cells[0,0],mcnemar_exact_two_sided_p=float(binomtest(b01,b01+b10,.5).pvalue) if b01+b10 else 1.0,delta=float(np.mean([r['delta'] for r in paired])),by_type={t:dict(n=sum(r['question_type']==t for r in paired),A=sum(r['A'] for r in paired if r['question_type']==t),P=sum(r['P'] for r in paired if r['question_type']==t)) for t in sorted({r['question_type'] for r in paired})})
    rng=np.random.default_rng(0);v=np.array([r['delta'] for r in paired]);pairedsummary['delta_ci95']=ci(v[rng.integers(0,len(v),size=(1000,len(v)))].mean(axis=1))
    b.write(b.OUT/'paired_comparison.json',dict(summary=pairedsummary,rows=paired))
    rep=[]
    for r in configs['A_repeat']:
        k=(r['scene_id'],r['qid'])
        if k in A:rep.append(dict(scene_id=k[0],qid=k[1],question_type=r['question_type'],first_answer=A[k]['answer'],repeat_answer=r['answer'],raw_different=A[k]['answer']!=r['answer'],normalized_different=b.run.normalize_answer(A[k]['answer'])!=b.run.normalize_answer(r['answer']),first_em=A[k]['strict_em'],repeat_em=r['strict_em']))
    repeat=dict(n=len(rep),raw_different=sum(r['raw_different'] for r in rep),normalized_different=sum(r['normalized_different'] for r in rep),first_em=float(np.mean([r['first_em'] for r in rep])),repeat_em=float(np.mean([r['repeat_em'] for r in rep])))
    repeat['delta']=repeat['repeat_em']-repeat['first_em'];repeat['normalized_disagreement_rate']=repeat['normalized_different']/len(rep)
    b.write(b.OUT/'repeat_comparison.json',dict(summary=repeat,rows=rep))
    # Cost counts every retained attempt; unknown usage is kept separate.
    attempts=[b.read(p) for p in sorted((b.OUT/'attempts').glob('*.json'))];totals=collections.defaultdict(lambda:dict(attempts=0,input_tokens=0,output_tokens=0,latency_seconds=0.,nominal_cost_cny=0.,unknown_usage=0))
    for r in attempts:
        v=totals[r['config']];v['attempts']+=1;v['latency_seconds']+=r['latency_seconds'];u=r.get('usage')
        if not u:v['unknown_usage']+=1;continue
        ip=u.get('prompt_tokens',0);op=u.get('completion_tokens',0);tier=1 if ip<=32768 else 1.5 if ip<=131072 else 3
        v['input_tokens']+=ip;v['output_tokens']+=op;v['nominal_cost_cny']+=(ip*tier+op*tier*10)/1e6
    b.write(b.OUT/'actual_usage.json',dict(by_config=totals,total_nominal_cost_cny=sum(v['nominal_cost_cny'] for v in totals.values()),billing='未知；仅按usage和未缓存公开标价估算，不等于实际扣费'))
    packet(configs['P']);reports(summary,pairedsummary,repeat,totals,transport)
    b.check()
def reports(summary,paired,repeat,costs,transport):
    overall=[];types=[]
    for c,s in summary.items():
        lo,hi=s['ci95']['strict_em'];overall.append([c,s['n'],f"{s['metrics']['strict_em']*100:.2f}%",f'{lo*100:.2f}–{hi*100:.2f}%',f"{s['metrics']['EM1']*100:.2f}%",f"{s['metrics']['EM1_refined']*100:.2f}%"])
        for t,v in s['by_type'].items():types.append([c,t,v['n'],f"{v['metrics']['strict_em']*100:.2f}%",f"{v['metrics']['ROUGE_L']*100:.2f}",f"{v['metrics']['CIDEr']*100:.2f}"])
    total=sum(v['nominal_cost_cny'] for v in costs.values())
    text='# Baseline v1实测报告\n\n'+table(overall,['配置','有效响应n','严格EM','95%题级bootstrap CI','官方EM@1','官方refined EM'])+'\n'+table(types,['配置','题型','n','严格EM','ROUGE-L×100','CIDEr×100'])
    text+='\n全部指标、分题型数值和总体95%区间见`metrics.csv/json`。1000次按题有放回抽样，种子0；BLEU/CIDEr/METEOR按重采样语料重新聚合，不把句级BLEU平均冒充语料BLEU。计数v2只在计数题上报告，参考冲突/不可解析保留在逐题结果。transport失败不进入模型准确率分母，缺失量另列。\n\n'
    text+='A/P严格EM配对表（行A正确/错误，列P正确/错误）：\n\n'+table([['A正确',paired['both_correct'],paired['A_only_correct']],['A错误',paired['P_only_correct'],paired['both_wrong']]],['','P正确','P错误'])
    text+=f"\n有效配对{paired['n']}；McNemar双侧精确检验p={paired['mcnemar_exact_two_sided_p']:.6g}；P−A={paired['delta']*100:.2f}个百分点，95%配对bootstrap区间[{paired['delta_ci95'][0]*100:.2f}, {paired['delta_ci95'][1]*100:.2f}]。\n\n"
    text+=table([[t,v['n'],v['A'],v['P'],f"{(v['P']-v['A'])/v['n']*100:.2f}"] for t,v in paired['by_type'].items()],['题型','n','A正确','P正确','差值pp'])
    text+=f"\n重复子集有效配对{repeat['n']}；原始答案不同{repeat['raw_different']}题；规范化答案不同{repeat['normalized_different']}题（{repeat['normalized_disagreement_rate']*100:.2f}%）；首次EM {repeat['first_em']*100:.2f}%，重复EM {repeat['repeat_em']*100:.2f}%，差{repeat['delta']*100:.2f}个百分点。这是该100题、两次调用的实测波动，不能当作总体噪声上限；重复子集为满足计数最少10题而调整了题型比例。\n\n"
    text+='论文参考（原表×100；非同模型/同样本/同训练设置）：\n\n'+table([['本次A',f"{summary['A']['metrics']['EM1']*100:.2f}",f"{summary['A']['metrics']['ROUGE_L']*100:.2f}",f"{summary['A']['metrics']['CIDEr']*100:.2f}"],['本次P',f"{summary['P']['metrics']['EM1']*100:.2f}",f"{summary['P']['metrics']['ROUGE_L']*100:.2f}",f"{summary['P']['metrics']['CIDEr']*100:.2f}"],['GPT-4o+GPT4Scene zero-shot','未知','37.7','未知'],['Qwen2-VL-7B GPT4Scene微调HDM','28.2','46.5','96.3']],['模型/设置','EM@1','ROUGE-L','CIDEr'])
    text+='\n[论文表2/12](https://arxiv.org/html/2501.01428v4)及`paper_reference.md`列出全部参考指标。P相对GPT-4o zero-shot ROUGE差'+f"{summary['P']['metrics']['ROUGE_L']*100-37.7:.2f}"+'，相对微调HDM EM差'+f"{summary['P']['metrics']['EM1']*100-28.2:.2f}"+'个百分点；这些是数值差，不能直接归因于方法。P采用32帧最长边512+BEV分图，论文闭源zero-shot为8帧拼图；本次无微调。A/P的多项输入差异意味着比较的是完整输入配置。\n\n'
    text+=table([[c,v['attempts'],v['input_tokens'],v['output_tokens'],f"{v['latency_seconds']/v['attempts']:.3f}",f"{v['nominal_cost_cny']:.6f}",v['unknown_usage']] for c,v in costs.items()],['配置','请求尝试','输入token','输出token','平均请求秒','标价估算元','usage缺失尝试'])
    text+=f'\n全部已知usage按公开未缓存标价合计¥{total:.6f}；实际扣费**未知**，未读取账单。终态链路失败{len(transport)}条；所有attempt含完整原始响应，见attempts/；每请求文本、图像路径/哈希/次序见requests/，可据保存图片还原base64请求。服务端GPU/显存/固定模型版本未知。\n\n人工复核包human_review/：P严格EM失败分层抽60条（不足60则全取），随机种子0；所有人工标签空白，没有以程序推断缺图或物体错误。完整val、其他模型、人工错误标签和实际账单未获得；本次仅是冻结500题基线。\n'
    b.md('report.md',text)
    b.md('README.md','# Baseline v1结果\n\n'+table([r for r in overall if r[0] in ['A','P']],['配置','有效n','严格EM','95%CI','官方EM@1','refined EM'])+'\n'+table([[t,v['n'],f"{v['A']/v['n']*100:.2f}%",f"{v['P']/v['n']*100:.2f}%"] for t,v in paired['by_type'].items()],['题型','n','A严格EM','P严格EM'])+f"\n500题、47个未用场景；另有A独立重复100题。P−A={paired['delta']*100:.2f}pp（95%CI {paired['delta_ci95'][0]*100:.2f}至{paired['delta_ci95'][1]*100:.2f}），McNemar p={paired['mcnemar_exact_two_sided_p']:.4g}。重复规范化答案变化{repeat['normalized_different']}/{repeat['n']}（{repeat['normalized_disagreement_rate']*100:.1f}%），EM差{repeat['delta']*100:.1f}pp，是本子集两次运行噪声观测。\n\nP官方ROUGE-L×100={summary['P']['metrics']['ROUGE_L']*100:.2f}，论文GPT-4o zero-shot=37.7；P官方EM@1={summary['P']['metrics']['EM1']*100:.2f}%，论文微调HDM=28.2%。模型/训练/样本/图像组织不同，数值不可直接归因。\n\n已知usage标价估算¥{total:.6f}，实际扣费未知；终态链路失败{len(transport)}条，未算模型答错。总体各项95%区间、全部官方指标及分题型值见metrics.csv和report.md。人工复核60条标签仍空白；完整val、服务端固定版本/硬件、实际账单缺失。本次无训练，未修改已有文件。\n")
if __name__=='__main__':main()
