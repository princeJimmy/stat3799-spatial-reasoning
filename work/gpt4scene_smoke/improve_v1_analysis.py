#!/usr/bin/env python3
"""Pre-registered development decisions, then single frozen test and factual reports."""
import argparse,collections,contextlib,csv,io,json,math,random,shutil,sys
from pathlib import Path
import numpy as np
from scipy.stats import binomtest
import improve_v1_experiment as exp
from improve_v1_prepare import OUT,ROOT,BASE,FINALBASE,read,sha,write
from improve_v1_rules import classify,postprocess
import baseline_v1 as b

def scoring_setup():
 if not (OUT/'deps').exists():shutil.copytree(BASE/'deps',OUT/'deps')
 b.OUT=OUT
 import baseline_v1_score as s
 return s
def matched_rows(stage,name,processed=False):
 source=read(OUT/'dev_set.json') if stage=='dev' else read(BASE/'eval_set.json');rows=[]
 for case in source:
  p=OUT/'responses'/f"{stage}_{name}_{case['scene_id']}_{case['qid']}.json"
  if not p.exists():continue
  response=read(p)
  if response['status']!='ok':continue
  raw=response['answer'];t=classify(case['prompt']);answer=postprocess(raw,t) if processed else raw
  item=dict(response,**case);item.update(question_type=t,answer=answer,model_full_output=raw,postprocessed=processed);rows.append(item)
 return rows
def score_rows(rows,s):
 for r in rows:
  r['strict_em']=b.run.score_answer(r['answer'],r['ref_captions'])['normalized_em'];r['EM1'],r['EM1_refined']=s.answer_match(s.official_clean(r['answer']),r['ref_captions'])
  if r['question_type']=='计数':r['count_v2']=s.score_count(r['answer'],r['ref_captions'])
 return rows
def key(r):return r['scene_id'],str(r['qid'])
def paired(a,z,metric):
 aa={key(x):x for x in a};zz={key(x):x for x in z};keys=sorted(aa.keys()&zz.keys());table=collections.Counter((aa[k][metric],zz[k][metric]) for k in keys);n01,n10=table[0,1],table[1,0]
 return dict(n=len(keys),both_correct=table[1,1],baseline_only_correct=n10,new_only_correct=n01,both_wrong=table[0,0],delta=sum(zz[k][metric]-aa[k][metric] for k in keys)/len(keys),mcnemar_exact_p=float(binomtest(n01,n01+n10,.5).pvalue) if n01+n10 else 1.)
def basic(rows):
 n=len(rows)
 return dict(n=n,strict_em=sum(x['strict_em'] for x in rows)/n,official_em=sum(x['EM1'] for x in rows)/n,refined_em=sum(x['EM1_refined'] for x in rows)/n)
def dev_results(specs):
 s=scoring_setup();rows={}
 for name in specs:
  rr=score_rows(matched_rows('dev',name),s)
  if name in ['P0','S2','S3','R1','R2']:
   rows[name if name=='P0' else name+'_raw']=rr
   rows['S1' if name=='P0' else name+'_post']=score_rows(matched_rows('dev',name,True),s)
  else:rows[name]=rr
 eligible=['P0','S1','S2_post','S3_post']+[x+'_post' for x in ['R1','R2'] if x in specs]
 common=set.intersection(*({key(r) for r in rows[c]} for c in eligible));assert common
 selection_rows={c:[x for x in rows[c] if key(x) in common] for c in eligible}
 stats={c:dict(**basic(rr),by_type={t:basic([x for x in rr if x['question_type']==t]) for t in sorted({x['question_type'] for x in rr})},paired_to_P0=paired(rows['P0'],rr,'strict_em')) for c,rr in rows.items()}
 def sortkey(c):
  v=basic(selection_rows[c]);name='P0' if c in ['P0','S1'] else c.split('_')[0];sp=specs[name]
  return v['strict_em'],v['refined_em'],v['official_em'],-sp['shots'],int(c=='P0'),int(not c.endswith('_post') and c!='S1')
 best=max(eligible,key=sortkey)
 return dict(stats=stats,selection_common_n=len(common),selection_stats={c:basic(rr) for c,rr in selection_rows.items()},winner=best),rows
def dev_table(summary):
 return '|方案|成功n|严格EM|refined EM|相对P0配对差pp|\n|---|---:|---:|---:|---:|\n'+''.join(f"|{c}|{v['n']}|{v['strict_em']:.2%}|{v['refined_em']:.2%}|{v['paired_to_P0']['delta']*100:.2f}|\n" for c,v in summary['stats'].items())
def select():
 assert not (OUT/'final_selected.json').exists(),'Selection already frozen'
 specs=exp.initial_specs();summary,rows=dev_results(specs);write(OUT/'dev_initial_results.json',summary)
 initial=summary['winner'];cmp=summary['stats'][initial]['paired_to_P0'];trigger=initial in ['S2_post','S3_post'] and cmp['delta']>=.05-1e-12 and cmp['mcnemar_exact_p']<=.1
 log=['# 开发实验与最终选择记录\n\n所有选择仅使用dev_set的200题；未读取测试模型输出做方案决策。开发集/训练示例/初始请求/选择规则均在首个模型调用前冻结，种子0。选择优先级：共同成功交集上的严格EM、官方refined EM、官方EM@1、较少示例、无后处理。输入均固定P，单因素消融不进入提示方案选择。\n\n## 初始开发轮\n\n'+dev_table(summary)+f"\n共同成功交集n={summary['selection_common_n']}；初始胜者{initial}。两轮可选调整的预定触发条件是S2/S3后处理后相对P0提升至少5pp且McNemar p≤0.1；本次触发={trigger}。\n"]
 if trigger:
  seed_spec=specs[initial.split('_')[0]]
  for name,shots in [('R1',1),('R2',3)]:
   specs[name]=dict(seed_spec,shots=shots);exp.extra_round(name,specs[name]);summary,rows=dev_results(specs);write(OUT/f'dev_{name}_results.json',summary)
   log.append(f"\n## 额外调整{name}\n\n只将每类示例数改为{shots}条；示例取冻结训练池同一顺序前缀，保留初始胜者的题型提示策略，图像与生成参数不变。\n\n"+dev_table(summary)+f"\n本轮后共同交集胜者：{summary['winner']}。\n")
 else:log.append('\n未触发额外调整，额外模型轮数为0；未根据测试结果修改任何方案。\n')
 name=summary['winner'];base='P0' if name in ['P0','S1'] else name.split('_')[0]
 chosen=dict(name=name,spec=specs[base],postprocess=(name=='S1' or name.endswith('_post')),selected_at=b.now(),dev_common_n=summary['selection_common_n'],dev_metrics=summary['selection_stats'][name],reason='highest pre-registered lexicographic development criteria; no test-outcome criterion')
 log.append('\n## 最终选择（测试调用前）\n\n'+json.dumps(chosen,ensure_ascii=False,indent=2)+'\n\n之后仅此方案在原冻结500题测试集调用一次；测试输出不用于回调示例、提示、后处理或参数。\n')
 (OUT/'dev_log.md').write_text(''.join(log));write(OUT/'dev_results.json',summary);write(OUT/'final_selected.json',chosen);write(OUT/'final_specs.json',specs)
 print('SELECTED',json.dumps(chosen,ensure_ascii=False),flush=True)
 return chosen
def table(rows,heads):return '|'+ '|'.join(heads)+'|\n|'+'|'.join('---' for _ in heads)+'|\n'+''.join('|'+ '|'.join(map(str,r))+'|\n' for r in rows)
def stratified_flips(rows,n=10):
 if len(rows)<=n:return sorted(rows,key=key)
 picked,_=b.stratified(rows,n,minimum=1);return picked
def test_analysis():
 s=scoring_setup();chosen=read(OUT/'final_selected.json');new=score_rows(matched_rows('test','final',chosen['postprocess']),s)
 # Baseline outputs are first loaded for comparative scoring only after final test calls finish.
 old=read(FINALBASE/'scores_P.json')['rows']
 old=[dict(x,question_type=classify(x['prompt'])) for x in old];old=score_rows(old,s);aa={key(x):x for x in old};nn={key(x):x for x in new};common=sorted(aa.keys()&nn.keys());assert common
 old=[aa[k] for k in common];new=[nn[k] for k in common];m=s.LocalMeteor();results={};metricrows=[]
 try:
  for name,rr in [('baseline_P',old),('final',new)]:
   point=s.quiet_score(rr,m);point['strict_em']=basic(rr)['strict_em'];conf=s.boot(rr,m,point,'test_'+name);groups={}
   for t in sorted({x['question_type'] for x in rr}):
    tr=[x for x in rr if x['question_type']==t];mm=s.quiet_score(tr,m);mm['strict_em']=basic(tr)['strict_em'];groups[t]=dict(n=len(tr),metrics=mm)
    for k,v in mm.items():metricrows.append(dict(config=name,type=t,n=len(tr),metric=k,value=v,ci_low='',ci_high=''))
   results[name]=dict(n=len(rr),metrics=point,ci95=conf,by_type=groups)
   for k,v in point.items():metricrows.append(dict(config=name,type='总体',n=len(rr),metric=k,value=v,ci_low=conf[k][0],ci_high=conf[k][1]))
   write(OUT/f'test_scored_{name}.json',dict(summary=results[name],rows=rr))
  # Use identical resampling indices, and cached exact corpus bootstrap scores.
  rng=np.random.default_rng(0);idx=rng.integers(0,len(common),size=(1000,len(common)));delta_ci={}
  for met,field in [('strict_em','strict_em'),('EM1','EM1'),('EM1_refined','EM1_refined')]:
   diff=np.array([z[field]-a[field] for a,z in zip(old,new)]);delta_ci[met]=s.ci(diff[idx].mean(axis=1))
  def rouge_scores(rr):
   tok=s.PTBTokenizer();pred={str(i):[{'caption':s.official_clean(x['answer'])}] for i,x in enumerate(rr)};refs={str(i):[{'caption':v.replace('\n',' ').strip()} for v in x['ref_captions']] for i,x in enumerate(rr)}
   return np.array(s.Rouge().compute_score(tok.tokenize(refs),tok.tokenize(pred))[1])
  rd=rouge_scores(new)-rouge_scores(old);delta_ci['ROUGE_L']=s.ci(rd[idx].mean(axis=1))
  bo=read(OUT/'bootstrap_test_baseline_P.json')['metric_samples'];bn=read(OUT/'bootstrap_test_final.json')['metric_samples']
  for metric in bo:delta_ci[metric]=s.ci(np.array(bn[metric])-np.array(bo[metric]))
 finally:m.close()
 comparisons={metric:paired(old,new,metric) for metric in ['strict_em','EM1_refined']};write(OUT/'test_comparison.json',dict(metrics=results,paired_tests=comparisons,paired_delta_ci95=delta_ci,common_successful_n=len(common),test_planned_n=500))
 with (OUT/'test_metrics.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(metricrows[0]));w.writeheader();w.writerows(metricrows)
 flips={}
 for label,direction in [('wrong_to_right',1),('right_to_wrong',-1)]:
  population=[]
  for a,z in zip(old,new):
   if z['strict_em']-a['strict_em']==direction:population.append(dict(scene_id=z['scene_id'],qid=z['qid'],question_type=z['question_type'],question=z['prompt'],references=z['ref_captions'],baseline_answer=a['answer'],model_full_output=z['model_full_output'],final_answer=z['answer'],images=z['images']))
  chosenflips=stratified_flips(population);flips[label]=dict(population_n=len(population),sampled_n=len(chosenflips),seed=0,rows=chosenflips)
 write(OUT/'test_flip_examples.json',flips)
 (OUT/'test_flip_examples.md').write_text('# 相对P的严格EM翻转样例\n\n每方向按新题型分层、种子0，最多10条，不足则全部。\n\n'+''.join('## '+label+'\n\n'+table([[x['scene_id']+'/'+str(x['qid']),x['question_type'],x['question'],x['baseline_answer'],x['final_answer'],json.dumps(x['references'],ensure_ascii=False)] for x in v['rows']],['题目','类型','问题','P答案','最终答案','参考'])+'\n' for label,v in flips.items()))
 finish_reports(results,comparisons,delta_ci,old,new)
def finish_reports(results,comparisons,delta_ci,old,new):
 # Implemented below; no inference or selection occurs in reporting.
 from improve_v1_reporting import finish
 finish(results,comparisons,delta_ci,old,new)
def flow():
 chosen=select();exp.test(chosen);test_analysis()
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('stage',choices=['flow','select','test_analysis']);a=ap.parse_args();{'flow':flow,'select':select,'test_analysis':test_analysis}[a.stage]()
