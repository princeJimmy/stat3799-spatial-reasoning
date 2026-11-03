"""Final factual artifacts, accounting and preservation checks; no model calls."""
import collections,csv,json
from pathlib import Path
from urllib.parse import urlsplit
import numpy as np
from improve_v1_prepare import OUT,ROOT,BASE,read,sha,write
from improve_v1_rules import classify

def finish(results,comparisons,delta_ci,old,new):
 from improve_v1_analysis import table
 attempts=[read(p) for p in sorted((OUT/'attempts').glob('*.json'))];starts=[read(p) for p in (OUT/'attempt_starts').glob('*.json')];by=collections.defaultdict(lambda:dict(attempts=0,successful=0,input_tokens=0,output_tokens=0,latency_seconds=0.,nominal_cny=0.,unknown_usage=0))
 for a in attempts:
  group=a['stage']+'/'+a['config'];v=by[group];v['attempts']+=1;v['successful']+=a['status']=='ok';v['latency_seconds']+=a['latency_seconds'];u=a.get('usage')
  if not u:v['unknown_usage']+=1;continue
  ip=u.get('prompt_tokens',0);op=u.get('completion_tokens',0);tier=1 if ip<=32768 else 1.5 if ip<=131072 else 3;v['input_tokens']+=ip;v['output_tokens']+=op;v['nominal_cny']+=(ip+10*op)*tier/1e6
 total=sum(v['nominal_cny'] for v in by.values());write(OUT/'actual_usage.json',dict(by_configuration=by,nominal_total_cny=total,actual_bill='未知：未读取费用账单',unreported_attempt_cost='未知' if any(v['unknown_usage'] for v in by.values()) else 'no usage-missing completed attempts',reserved_budget_cny=sum(x['reserved_cost_cny'] for x in starts)))
 dev=read(OUT/'dev_results.json');selected=read(OUT/'final_selected.json');stats=dev['stats'];base=stats['P0'];devdisplay=[];devcsv=[]
 # Usage belongs to an underlying inference condition; postprocessed rows reuse it.
 for c,v in stats.items():
  source='P0' if c in ['P0','S1'] else c.removesuffix('_raw').removesuffix('_post');usage=by.get('dev/'+source,{});n=usage.get('successful',0);avg=usage.get('input_tokens',0)/n if n else None
  devdisplay.append([c,v['n'],f"{v['strict_em']*100:.2f}%",f"{v['refined_em']*100:.2f}%",f"{v['paired_to_P0']['delta']*100:.2f}",f'{avg:.1f}' if avg is not None else '未知'])
  devcsv.append(dict(config=c,n=v['n'],strict_em=v['strict_em'],official_em=v['official_em'],refined_em=v['refined_em'],paired_delta_vs_P0=v['paired_to_P0']['delta'],mcnemar_p=v['paired_to_P0']['mcnemar_exact_p'],mean_input_tokens=avg,mean_output_tokens=usage.get('output_tokens',0)/n if n else None,source_configuration=source))
  for t,sub in v['by_type'].items():devcsv.append(dict(config=c+' / '+t,n=sub['n'],strict_em=sub['strict_em'],official_em=sub['official_em'],refined_em=sub['refined_em'],paired_delta_vs_P0='',mcnemar_p='',mean_input_tokens='',mean_output_tokens='',source_configuration=source))
 with (OUT/'dev_metrics.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(devcsv[0]));w.writeheader();w.writerows(devcsv)
 ab=[]
 for c in ['no_bev','frames16','frames8','res384']:
  v=stats[c];uu=by['dev/'+c];bu=by['dev/P0'];ratio=(uu['input_tokens']/uu['successful'])/(bu['input_tokens']/bu['successful'])-1
  ab.append([c,v['n'],f"{v['strict_em']*100:.2f}%",f"{v['paired_to_P0']['delta']*100:.2f}",f"{uu['input_tokens']/uu['successful']:.1f}",f'{ratio*100:.1f}%'])
 metricdisplay=[];delta_rows=[]
 for metric in results['final']['metrics']:
  aa=results['baseline_P']['metrics'][metric];zz=results['final']['metrics'][metric];lo,hi=results['final']['ci95'][metric];dl,dh=delta_ci[metric]
  metricdisplay.append([metric,f'{aa*100:.2f}',f'{zz*100:.2f}',f'[{lo*100:.2f}, {hi*100:.2f}]',f'{(zz-aa)*100:.2f}',f'[{dl*100:.2f}, {dh*100:.2f}]'])
  delta_rows.append(dict(metric=metric,baseline_value=aa,final_value=zz,delta=zz-aa,delta_ci_low=dl,delta_ci_high=dh))
 with (OUT/'test_paired_metric_deltas.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(delta_rows[0]));w.writeheader();w.writerows(delta_rows)
 typetable=[]
 for t,v in results['final']['by_type'].items():
  a=results['baseline_P']['by_type'][t];typetable.append([t,v['n'],f"{a['metrics']['strict_em']*100:.2f}%",f"{v['metrics']['strict_em']*100:.2f}%",f"{(v['metrics']['strict_em']-a['metrics']['strict_em'])*100:.2f}",f"{a['metrics']['EM1_refined']*100:.2f}%",f"{v['metrics']['EM1_refined']*100:.2f}%"])
 testplan=read(OUT/'test_request_plan.json');ledger=[]
 plans=[read(OUT/'dev_request_plan.json')]+[read(p) for p in sorted(OUT.glob('R?_request_plan.json'))]+[testplan]
 allcells=[c for p in plans for c in p['cells']]
 for c in allcells:
  p=OUT/'responses'/f"{c['cell_id']}.json";response=read(p) if p.exists() else {};ledger.append(dict(cell_id=c['cell_id'],stage=c['stage'],config=c['config'],scene_id=c['scene_id'],qid=c['qid'],status=response.get('status','not_terminal'),request_path=str(OUT/'requests'/p.name),response_path=str(p) if p.exists() else None,response_id=response.get('response_id'),attempts=sum(a['cell_id']==c['cell_id'] for a in attempts)))
 for filename,data in [('ledger.jsonl',ledger),('attempt_ledger.jsonl',attempts)]:
  with (OUT/filename).open('w') as f:
   for r in data:f.write(json.dumps(r,ensure_ascii=False)+'\n')
 checks=[]
 for c in allcells:
  qp=OUT/'requests'/f"{c['cell_id']}.json"
  if not qp.exists():checks.append(c['cell_id']+':missing request');continue
  q=read(qp)
  if q['prompt']!=c['prompt'] or q['images']!=c['images'] or q['generation']!=c['generation']:checks.append(c['cell_id']+':request mismatch')
  if sum(a['cell_id']==c['cell_id'] for a in attempts)>4:checks.append(c['cell_id']+':retry cap')
 protected=read(OUT/'protected_files_sha256.json');changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or sha(ROOT/p)!=h]
 # Prompt/code freezing precedes every actual test request. Frozen source hashes still match.
 frozen_bad=[n for n,h in testplan['code_sha256'].items() if sha(ROOT/n)!=h]
 for c in testplan['cells']:
  import hashlib
  if hashlib.sha256(c['prompt'].encode()).hexdigest()!=testplan['prompts'][c['cell_id']]:frozen_bad.append(c['cell_id'])
 test_attempts=[a for a in attempts if a['stage']=='test'];first_test=min(a['started_at'] for a in test_attempts);assert first_test>=testplan['created_at']
 assert sha(OUT/'dev_log.md')==testplan['dev_log_sha256']
 assert sha(OUT/'dev_set.json')==read(OUT/'sampling_plan.json')['dev_set_sha256']
 assert not {x['scene_id'] for x in read(OUT/'dev_set.json')}&{x['scene_id'] for x in read(BASE/'eval_set.json')}
 assert len({(x['scene_id'],x['qid']) for x in new})==len(new)
 validation=dict(complete=len(new)==500,planned_test_n=500,valid_paired_n=len(new),test_cells=len(testplan['cells']),dev_cells=len(allcells)-500,protected_files=len(protected),protected_files_changed=changed,frozen_code_or_prompt_mismatches=frozen_bad,request_errors=checks,first_test_started_at=first_test,freeze_created_at=testplan['created_at'],scene_overlap=0,all_response_ids_unique=len({x.get('response_id') for x in attempts if x['status']=='ok'})==sum(x['status']=='ok' for x in attempts),recorded_transport_failures=sum(x['status']!='ok' for x in attempts),unknown_completion_starts=len(starts)-len(attempts),test_configurations=['final'],selection_source='development only')
 write(OUT/'validation.json',validation)
 assert not changed and not frozen_bad and not checks
 costtable=table([[c,v['attempts'],v['successful'],v['input_tokens'],v['output_tokens'],f"{v['nominal_cny']:.6f}",v['unknown_usage']] for c,v in by.items()],['阶段/配置','尝试','成功','输入token','输出token','标价元','usage缺失'])
 report='# Improve v1完整报告\n\n开发集200题，来自原23个场景；排除全部历史问题ID及同场景规范化问句，与冻结测试场景完全隔离。官方训练标注25,563条；按新题型候选各20条，基准每类2条，不附示例图片，不使用val示例。数据/示例/请求清单哈希均在调用前保存。\n\n## 开发候选与消融\n\n'+table(devdisplay,['方案','成功n','严格EM','refined EM','相对P0配对差pp','平均输入token'])+'\nS1复用P0，不调用模型；S2/S3及可选R轮均单列后处理前后。选择仅用共同成功交集，详见dev_log.md和selection_protocol.json。\n\n'+table(ab,['消融','成功n','严格EM','相对P0差pp','平均输入token','相对P0输入变化'])+'\n消融每次仅改变一个视觉输入因素，prompt与参数保持P0。完整分题型开发指标见dev_metrics.csv。\n\n## 冻结最终方案\n\n'+json.dumps(selected,ensure_ascii=False,indent=2)+'\n\n开发日志保存后，test_request_plan.json冻结最终代码、每题prompt哈希及原测试清单哈希，然后一次性执行500题。没有根据测试结果重选方案，也没有在测试集上运行其他新候选。\n\n## 测试总体指标\n\n'+table(metricdisplay,['指标','原P×100','最终×100','最终95%CI×100','差×100','配对差95%CI×100'])+'\nEM和语言指标表均×100；CIDEr沿用官方原始尺度再×100。1000次题级有放回bootstrap，种子0；语料BLEU/CIDEr/METEOR在重采样语料重新聚合，基线/最终使用相同题序与抽样索引。非场景聚类置信区间。\n\n'+table(typetable,['新题型','有效配对n','P严格EM','最终严格EM','差pp','P refined','最终 refined'])
 report+='\nMcNemar双侧精确检验：\n\n'+table([[k,v['n'],v['both_correct'],v['baseline_only_correct'],v['new_only_correct'],v['both_wrong'],f"{v['mcnemar_exact_p']:.6g}"] for k,v in comparisons.items()],['指标','配对n','均对','仅P对','仅最终对','均错','p'])+'\n翻转样例每方向按新题型分层抽最多10条，种子0，见test_flip_examples.md/json；标签只表示EM翻转，不声称已完成视觉语义人工核验。\n\n## 请求与成本\n\n'+costtable+f"\n已知usage按未缓存公开标价合计¥{total:.6f}；实际扣费未知。请求/响应、开始记录、HTTP状态、usage、延迟和原始响应全部保留；链路失败不进入准确率分母，不静默删除。详情actual_usage.json、ledger.jsonl、attempt_ledger.jsonl。\n\n保留检查：{len(protected)}个先前文件哈希核验，变化{len(changed)}；冻结代码/prompt差异{len(frozen_bad)}。模型仍为qwen3-vl-plus浮动别名，temperature0/top_p1/enable_thinkingFalse/max_tokens256；未训练，服务端固定版本及硬件未知。\n"
 (OUT/'report.md').write_text(report)
 comparison=comparisons['strict_em'];r0=results['baseline_P'];rf=results['final'];lo,hi=rf['ci95']['strict_em'];dl,dh=delta_ci['strict_em']
 short='# Improve v1结果\n\n开发集200题/23场景，与测试场景无交集；few-shot来自官方train，每类候选20条。模型/解码与P一致。\n\n'+table([[r[0],r[1],r[2],r[4]] for r in devdisplay if r[0] not in ['no_bev','frames16','frames8','res384']],['开发方案','n','严格EM','相对P0差pp'])+'\n'+table([[r[0],r[2],r[3],r[5]] for r in ab],['单因素消融','严格EM','相对P0差pp','输入token变化'])
 short+=f"\n最终选择 **{selected['name']}**，依据冻结的开发集排序规则；调整过程见dev_log.md。只在原500题测试集运行此方案一次。\n\n测试严格EM：P {r0['metrics']['strict_em']:.2%} → 最终 {rf['metrics']['strict_em']:.2%}（最终95%CI {lo:.2%}–{hi:.2%}）；配对差{comparison['delta']*100:.2f}pp（95%CI {dl*100:.2f}–{dh*100:.2f}），McNemar p={comparison['mcnemar_exact_p']:.4g}。refined EM {r0['metrics']['EM1_refined']:.2%}→{rf['metrics']['EM1_refined']:.2%}，McNemar p={comparisons['EM1_refined']['mcnemar_exact_p']:.4g}。\n\n已知usage标价估算¥{total:.4f}，实际扣费未知；有效测试配对{len(new)}/500。全套官方指标/置信区间、分题型值、翻转样例见report.md及CSV/JSON。先前{len(protected)}个文件未变；固定服务端版本和实际账单未知。\n"
 (OUT/'README.md').write_text(short)
 print('FINAL',json.dumps(dict(selected=selected['name'],n=len(new),strict_em=rf['metrics']['strict_em'],paired=comparison,cost_cny=total,validation=validation),ensure_ascii=False),flush=True)
