import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {Workbook, SpreadsheetFile, FileBlob} from '@oai/artifact-tool';

// Run only after analyze_object_verify.py summarize has produced final analysis.json.
// This builder reads frozen evidence and never calls a model or modifies JSON sources.
const dir=path.dirname(fileURLToPath(import.meta.url)), out=path.dirname(dir);
const read=async name=>JSON.parse(await fs.readFile(path.join(out,name),'utf8'));
const data=await read('analysis.json'), plan=await read('plan.json'), reference=await read('reference_frozen.json');
const observations=[...data.observations].sort((a,b)=>a.cell_id.localeCompare(b.cell_id));
const inventories=[...data.inventories].sort((a,b)=>a.cell_id.localeCompare(b.cell_id));
const calls=[...data.calls].sort((a,b)=>a.cell_id.localeCompare(b.cell_id));
if(observations.length!==12 || inventories.length!==3 || calls.length!==15) throw new Error('Expected 12 verification records and 3 inventory records');
if(new Set(calls.map(r=>r.cell_id)).size!==15 || data.summary.api_attempts>15) throw new Error('Duplicate calls or budget exceeded');
if(calls.some(r=>r.status==='pending'||r.status==='running')) throw new Error('Analysis is not final');
if(data.human_confirmed!==false || reference.human_confirmed!==false) throw new Error('Reference wording must be reviewed if human confirmation changes');
const names=['概览','12条核验','独立扫描','同帧旧表对照','独立盲核证据','API用量费用','冻结协议'];
const wb=Workbook.create();
const sheets=Object.fromEntries(names.map(n=>[n,wb.worksheets.add(n)]));
const [main,verify,scan,compare,blind,usage,protocol]=names.map(n=>sheets[n]);
const ink='#172B4D',blue='#244A73',pale='#F2F6FA',muted='#52657A';
const col=n=>{let s='';for(n++;n;n=Math.floor((n-1)/26))s=String.fromCharCode(65+(n-1)%26)+s;return s;};
const val=(s,c,v)=>{s.getRange(c).values=[[v??null]];};
const fx=(s,c,f)=>{s.getRange(c).formulas=[[f]];};
const scalar=(s,c)=>s.getRange(c).values[0][0];
const txt=v=>v==null?'':typeof v==='string'?v:Array.isArray(v)?v.map(txt).join('\n'):typeof v==='object'?Object.entries(v).map(([k,x])=>`${k}: ${txt(x)}`).join('\n'):String(v);
const excerpt=(v,n=140)=>{const s=txt(v);return s.length>n?s.slice(0,n)+'…（全文见 JSON）':s;};
const displayApi=r=>{if(r.api)return r.api;try{return JSON.parse(r.call.raw_answer.trim().replace(/^```(?:json)?\s*/, '').replace(/\s*```$/, ''));}catch{return null;}};
const zh=v=>({visible:'可读',absent:'未出现',unclear:'未读清',clear:'清楚',ambiguous:'有歧义',unestablished:'未建立',chair:'椅子',not_chair:'非椅子',uncertain:'未决',yes:'是',no:'否',retained:'保留',rejected:'排除',unresolved:'未决',disagreement:'双审分歧',invalid_or_failed:'失败或无效',eligible_observation:'可纳入观测',excluded:'排除',pending:'待定',verify:'目标核验',inventory:'独立扫描',valid:'通过',invalid:'字段规则不符',not_parsed:'未解析',ok:'成功'}[v]??(v==null?'不可用':String(v)));
const yes=v=>v===true?'是':v===false?'否':'不可用';
const statusDetail=r=>r.schema_error||txt(r.api_error)||r.exception_class||'';
const stageNames={id_visibility:'1 编号可读性',association:'2 编号与物体绑定',category:'3 可见类别',scope:'4 题目范围'};
const apiEvidenceKey={id_visibility:'id',association:'association',category:'category',scope:'scope'};
const strata={clear_candidate:'预定清楚候选',suspected_wrong_binding:'疑似错误绑定',extra_visible_id_probe:'额外 ID26 探针',occlusion_and_candidate_table_omission:'遮挡及候选表缺行',cropped_uncertain:'裁切未决',suspected_wrong_frame:'疑似错帧',nonchair_control:'非椅子对照',suspected_projection_binding:'疑似投影绑定'};
const costFmt='0.000000;[Red]-0.000000;0.000000';
const widths=(s,ws,end)=>ws.forEach((w,i)=>{s.getRange(`${col(i)}1:${col(i)}${end}`).format.columnWidthPx=w;});
const setup=(s,ws,end,title)=>{
  s.showGridLines=false; const r=s.getRange(`A1:${col(ws.length-1)}${end}`);
  r.format={font:{name:'Arial',size:10,color:ink},verticalAlignment:'center',rowHeight:25};
  widths(s,ws,end);val(s,'A2',title);s.getRange('A2').format.font={name:'Arial',size:15,bold:true,color:ink};
  s.getRange(`A2:${col(ws.length-1)}2`).format.borders={bottom:{style:'thin',color:blue}};
};
const note=(s,row,text,last='J')=>{val(s,`A${row}`,text);s.getRange(`A${row}:${last}${row}`).format.rowHeight=24;s.getRange(`A${row}`).format.font={name:'Arial',size:10,color:muted,italic:true};};
const fit=(s,rows,start,ws,min=36)=>rows.forEach((row,i)=>{
  const n=Math.max(...row.map((v,j)=>txt(v).split('\n').reduce((a,line)=>a+Math.max(1,Math.ceil([...line].reduce((x,ch)=>x+(ch.charCodeAt(0)>255?1:.52),0)/Math.max(5,(ws[j]-14)/13))),0)));
  s.getRange(`A${start+i}:${col(ws.length-1)}${start+i}`).format.rowHeight=Math.max(min,n*13+10);
});
const header=(s,row,last)=>{s.getRange(`A${row}:${last}${row}`).format={fill:blue,font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},horizontalAlignment:'center',verticalAlignment:'center',wrapText:true,rowHeight:42,borders:{insideVertical:{style:'thin',color:'#FFFFFF'}}};};
const table=(s,start,headers,rows,name,ws)=>{
  const last=col(headers.length-1),end=start+rows.length;
  s.getRange(`A${start}:${last}${start}`).values=[headers];
  if(rows.length){s.getRange(`A${start+1}:${last}${end}`).values=rows;s.tables.add(`A${start}:${last}${end}`,true,name);s.getRange(`A${start+1}:${last}${end}`).format={fill:'#FFFFFF',wrapText:true,verticalAlignment:'top'};for(let r=start+1;r<=end;r++)if((r-start)%2===0)s.getRange(`A${r}:${last}${r}`).format.fill=pale;fit(s,rows,start+1,ws);}
  header(s,start,last);return end;
};
const statusColors=(s,range)=>{
  for(const [text,fill,color] of [['未决','#FFF2CC','#7F6000'],['待定','#FFF2CC','#7F6000'],['双审分歧','#FFF2CC','#7F6000'],['不可用','#FFF2CC','#7F6000'],['不可评估','#FFF2CC','#7F6000'],['失败或无效','#FCE4D6','#9C3D10'],['字段规则不符','#FCE4D6','#9C3D10'],['排除','#FCE4D6','#9C3D10'],['保留','#E2F0D9','#375623'],['可纳入观测','#E2F0D9','#375623']])s.getRange(range).conditionalFormats.add('containsText',{text,format:{fill,font:{color}}});
};
const close=(v,x,label)=>{if(typeof v!=='number'||Math.abs(v-x)>1e-9)throw new Error(`${label}: ${v} != ${x}`);};

// One row per attempted request. Rates are the only editable calculation inputs.
const uw=[70,100,100,100,105,105,105,105,105,110,110,145,150,190,290];
setup(usage,uw,30,'API 用量与公开价估算');usage.tabColor='#8EA6BD';
note(usage,3,'估算币种：人民币；单价单位为元/百万 tokens。未计缓存优惠；实际账单、免费额度及折扣未知。','O');
usage.getRange('A5:D5').values=[['输入单价',plan.pricing.input_cny_per_million,'输出单价',plan.pricing.output_cny_per_million]];
usage.getRange('B5').format.fill='#FFF2CC';usage.getRange('D5').format.fill='#FFF2CC';usage.getRange('B5').setNumberFormat('0.00');usage.getRange('D5').setNumberFormat('0.00');
note(usage,6,`价格来源（${plan.pricing.checked_date}）：${plan.pricing.source}`,'O');
note(usage,7,'北京地域、单次输入不超过 32K tokens；图像 tokens 已包含在输入量，不重复计费。','O');
const ur=calls.map(r=>[r.cell_id,zh(r.kind),yes(r.api_attempted),zh(r.status),zh(r.schema_status),r.elapsed_seconds??null,r.input_tokens??null,r.output_tokens??null,r.image_tokens??null,r.cached_tokens??null,null,null,r.returned_model??plan.model,r.response_id??'',statusDetail(r)]);
table(usage,9,['调用','类型','已尝试','API 状态','字段校验','耗时（秒）','输入 tokens','输出 tokens','图像 tokens','缓存 tokens','输入+输出','估算费用（元）','返回模型','响应 ID','错误说明'],ur,'ApiUsage',uw);
const callRow=new Map(calls.map((r,i)=>[r.cell_id,10+i]));
for(let i=0;i<calls.length;i++){const n=i+10;fx(usage,`K${n}`,`=IF(AND(ISNUMBER(G${n}),ISNUMBER(H${n})),G${n}+H${n},"n.a.")`);fx(usage,`L${n}`,`=IF(AND(ISNUMBER(G${n}),ISNUMBER(H${n}),G${n}<=32000),(G${n}*$B$5+H${n}*$D$5)/1000000,"n.a.")`);}
val(usage,'A26','合计');
for(const c of ['F','G','H','I','J','K','L'])fx(usage,`${c}26`,`=IF(COUNT(${c}10:${c}24)=15,SUM(${c}10:${c}24),"n.a.")`);
usage.getRange('A26:O26').format={font:{bold:true,color:ink},borders:{top:{style:'thin',color:blue}}};
usage.getRange('F10:F26').setNumberFormat('0.000');usage.getRange('G10:K26').setNumberFormat('#,##0');usage.getRange('L10:L26').setNumberFormat(costFmt);usage.getRange('F10:L26').format.horizontalAlignment='right';
note(usage,28,'总费用只有每条用量均齐全时才给出；缺失保留 n.a.。本表不把缺失用量当成零。','O');
note(usage,29,'来源：analysis.json → calls；完整原始响应及用量：ledger.json。','O');
usage.freezePanes.freezeRows(9);usage.freezePanes.freezeColumns(1);statusColors(usage,'D10:E24');

// The 12 binding outcomes and count scope remain distinct.
const vw=[65,125,65,65,100,90,100,90,105,130,110,140,135,210];
const stages=observations.flatMap(r=>Object.keys(stageNames).map(k=>{const d=displayApi(r);return[r.cell_id,r.frame_id,r.target_id,stageNames[k],zh(d?.[k]),zh(r.reference.review_a[k]),zh(r.reference.review_b[k]),zh(r.reference.stage_consensus[k]),!r.api?'字段规则不符，不评分':r.stage_agreement[k]===null?'双审分歧/不可比':r.stage_agreement[k]?'一致':'不一致',excerpt(d?.evidence?.[apiEvidenceKey[k]],100),d?.category_label??'',excerpt(d?.uncertainties,100),`analysis.json → observations.${r.cell_id}.${r.api?'api':'call.raw_answer'}`,!r.api?`原始字段仅诊断。${r.call.schema_error}`:r.reference.stage_consensus[k]==='disagreement'?'保留双审分歧；不使用 API 裁决':'暂定共识，未人工确认'];}));
setup(verify,vw,26+stages.length,'12 条目标观测核验');verify.tabColor=blue;
note(verify,3,'绑定结论仅判断“这个 ID 是否可靠指向椅子”；范围与计数资格另列。','N');
note(verify,4,'历史分类只用于下方对照展示，未进入本轮模型输入；类别与绑定共识均非人工真值。','N');
const vr=observations.map(r=>[r.cell_id,r.scene_id,r.frame_id,r.target_id,zh(r.api?.id_visibility),zh(r.api?.association),zh(r.api?.category),zh(r.api?.scope),zh(r.binding_decision),zh(r.count_eligibility),zh(r.binding_reference),Object.entries(r.reference.stage_consensus).filter(([,v])=>v==='disagreement').map(([k])=>stageNames[k]).join('\n')||'无',null,strata[r.sampling_stratum]??r.sampling_stratum]);
table(verify,6,['核验','场景','帧','目标 ID','API 编号','API 绑定','API 类别','API 范围','绑定结论','计数资格','双审绑定共识','双审阶段分歧','单条费用（元）','预定选样层'],vr,'VerificationResults',vw);
observations.forEach((r,i)=>fx(verify,`M${7+i}`,`='API用量费用'!L${callRow.get(r.cell_id)}`));
verify.getRange('M7:M18').setNumberFormat(costFmt);verify.getRange('M7:M18').format.horizontalAlignment='right';statusColors(verify,'E7:L18');
note(verify,20,'计数资格仅按 API 自报字段计算，非人工核实。可纳入观测不等于完整覆盖；未读清、绑定歧义不算已证实排除。','N');
note(verify,21,'颜色：绿色为保留/可纳入观测，橙色为排除，黄色为未决/待定/分歧。','N');
note(verify,23,'四阶段逐项对照：双审阶段不一致时，不计算该阶段的“相符”，并保留两份原始标签。','N');
table(verify,24,['核验','帧','目标 ID','核验阶段','API','审查 A','审查 B','暂定共识','API 对共识','API 依据摘录','API 类别原文','API 不确定性摘录','完整 JSON 定位','参照性质'],stages,'StageComparisons',vw);
statusColors(verify,`E25:I${24+stages.length}`);verify.freezePanes.freezeRows(6);verify.freezePanes.freezeColumns(4);

// Three unprimed inventories, then their candidate records.
const sw=[65,125,65,90,100,110,110,110,280,390,290,200];
const candidates=data.omission_comparison;
const invalidRaw=(data.inventory_raw_diagnostics??[]).filter(d=>d.formal_schema_status!=='valid').flatMap(d=>d.candidates.map(c=>({inventory_id:d.inventory_id,...inventories.find(i=>i.cell_id===d.inventory_id),...c.raw_candidate,candidate_index:c.index,diagnostic_only:true,row_schema_status:c.row_schema_status,violations:c.violations,row_error:c.row_error,comparisons:c.comparisons})));
const displayCandidates=[...candidates,...invalidRaw];
const validInventoryN=inventories.filter(r=>r.call.schema_status==='valid').length;
setup(scan,sw,19+displayCandidates.length,'独立单帧扫描');scan.tabColor=blue;
note(scan,3,'三个独立请求均未提供目标 ID 或旧候选清单。候选记录不是完整场景对象集合。','L');
note(scan,4,'null 或绑定模糊的候选不能自动匹配，也不能算补漏成功；重复 ID 同样不能算新增证据。','L');
const sr=inventories.map(r=>{const c=data.scan_reference_coverage.find(x=>x.inventory_id===r.cell_id),d=(data.inventory_raw_diagnostics??[]).find(x=>x.inventory_id===r.cell_id);return[r.cell_id,r.scene_id,r.frame_id,zh(r.call.status),zh(r.call.schema_status),r.api?.candidates?.length??d?.candidates?.length??null,c?.reference_clear_chair_ids?.join(', ')??'不可评估',c?.returned_clear_chair_ids?.join(', ')??'不可评估',c?(c.reference_ids_not_returned_as_clear_chairs.join(', ')||'无'):'校验未通过，不能解释为无遗漏',null,r.call.schema_error||'小型暂定可见 ID 参照，不能代表全部物理对象',r.api?`analysis.json → inventories.${r.cell_id}`:`analysis.json → inventory_raw_diagnostics.${r.cell_id}`];});
table(scan,6,['扫描','场景','帧','API 状态','字段校验','原始记录数','双审清楚椅 ID','API 清楚椅 ID','参照遗漏评估','扫描费用（元）','字段问题 / 覆盖限制','完整 JSON 定位'],sr,'InventoryOverview',sw);
inventories.forEach((r,i)=>fx(scan,`J${7+i}`,`='API用量费用'!L${callRow.get(r.cell_id)}`));scan.getRange('J7:J9').setNumberFormat(costFmt);
note(scan,11,'下表保留未通过校验的原始候选，供错误诊断；不修复、不补评分、不计成功。','L');
note(scan,12,'I03 原文把 ID12 与 ID23 分列为椅子；盲审提示两 ID 可能投影于同一可见椅体，不能按两把相加。','L');
const cr=displayCandidates.map(r=>[r.inventory_id,r.scene_id,r.frame_id,r.object_id??'null（未绑定）',zh(r.association),zh(r.category),zh(r.scope),r.diagnostic_only?'不计成功':yes(r.duplicate_api_id),r.location,r.evidence,txt(r.uncertainties),r.diagnostic_only?`未通过校验，仅诊断\n本行：${r.row_schema_status==='invalid'?'违规':'局部有效，仍不重评分'}\n${txt(r.violations)}\n${r.row_error??''}`:`双审清楚椅：${yes(r.blind_both_clear_chair)}\n双审范围内：${yes(r.blind_both_in_scope)}\n候选索引：${r.candidate_index}`]);
table(scan,14,['扫描','场景','帧','原始返回 ID','API 绑定','API 类别','API 范围','计分/重复状态','位置原文','可见依据原文','不确定性原文','校验诊断 / 双审状态'],cr,'InventoryCandidates',sw);statusColors(scan,`E15:G${14+cr.length}`);scan.freezePanes.freezeRows(6);scan.freezePanes.freezeColumns(3);

// Same-frame table gaps are not new scene objects. One candidate × one old table.
const comparisons=displayCandidates.flatMap(r=>r.comparisons.map(c=>({r,c})));
const cw=[65,80,100,110,125,95,95,95,110,110,110,120,290];
setup(compare,cw,8+comparisons.length,'独立扫描与旧 C2 / C4 同帧表对照');compare.tabColor=blue;
note(compare,3,'缺少 ID/帧行只是候选表缺口；同 ID 在其他帧已出现，仍是场景表中的已知 ID。','M');
note(compare,4,'暂定补充椅子证据 ≠ 新物理对象；范围内新增证据还需范围共识和无具体计数障碍。','M');
note(compare,5,'未通过校验的扫描只展示原始文本对照，补漏指标不可评估；null 不自动匹配。','M');
const cm=comparisons.map(({r,c})=>{
  if(r.diagnostic_only)return[r.inventory_id,r.frame_id,r.object_id??'null',c.old_cell,c.same_frame_row_present?'有同帧行':'无同帧行',r.object_id==null?'不自动匹配':yes(!c.same_frame_row_present),yes(c.known_id_elsewhere),yes(c.same_frame_row_present||c.known_id_elsewhere),yes(c.id_mentioned_in_old_text),'未评分','不可评估','不可评估',`未通过校验，仅诊断。${r.object_id==null?'null 不算成功。':c.known_id_elsewhere?'同 ID 在别帧已知，不是全场景新增对象。':'缺行不证明新物理对象。'}${r.inventory_id==='I03'&&['12','23'].includes(String(r.object_id))?'12/23 可能投影于同一可见椅体。':''}`];
  return[r.inventory_id,r.frame_id,r.object_id??'null',c.old_cell,c.same_frame_rows.length?c.same_frame_rows.map(x=>`#${x.observation_index} ${x.category}/${x.in_scope}`).join('\n'):'无同帧行',yes(c.candidate_table_gap),yes(c.known_id_elsewhere),yes(c.known_id_in_scene_table),yes(c.id_mentioned_in_old_text),yes(r.blind_both_clear_chair),yes(c.provisional_added_chair_evidence),yes(c.provisional_added_in_scope_evidence),r.object_id==null?'未读清/未绑定：不算成功':c.known_id_elsewhere?'同 ID 已在其他帧出现；不能称为全场景新增对象':c.known_id_in_scene_table?'旧场景表已有该 ID':c.provisional_added_chair_evidence?'仅暂定补充观察证据，未证明新的物理对象':'未形成可靠补充证据'];
});
table(compare,7,['扫描','帧','API ID','旧调用','旧同帧行（类别/范围）','候选表缺行','其他帧已知','场景表已知','旧正文提及','双审清楚椅','暂定补充椅证据','暂定补充范围内证据','解释'],cm,'OldFrameComparisons',cw);
compare.freezePanes.freezeRows(7);compare.freezePanes.freezeColumns(4);

// Both fresh-context assistant reviews are preserved, including disagreements.
const bw=[70,80,125,65,100,95,100,90,410,360,245];
const br=observations.flatMap(r=>['a','b'].map(w=>{const v=r.reference[`review_${w}`];return[r.cell_id,`盲审 ${w.toUpperCase()}`,r.scene_id,r.frame_id,r.target_id,zh(v.id_visibility),zh(v.association),`${zh(v.category)} / ${zh(v.scope)}`,v.evidence,txt(v.uncertainties),`reference_frozen.json → rows.${r.cell_id}.review_${w}`];}));
const bi=['a','b'].flatMap(w=>reference[`inventories_${w}`].flatMap(inv=>inv.candidates.map((r,i)=>[inv.inventory_id,`盲审 ${w.toUpperCase()}`,inv.scene,inv.frame,r.object_id??'null','未单列',zh(r.association),`${zh(r.category)} / ${zh(r.scope)}`,`${r.location}\n${r.evidence}`,txt(r.uncertainties),`reference_frozen.json → inventories_${w}.${inv.inventory_id}.candidates[${i}]`])));
const histories=observations.flatMap(r=>(r.old_observations.length?r.old_observations:[null]).map(o=>[r.cell_id,r.scene_id,r.frame_id,r.target_id,o?.old_cell??'无对应旧观察',o?.observation_index??null,o?.category??'',o?.in_scope??'',o?.evidence??'',txt(o?.unresolved),o?'仅展示，未输入核验模型':'不推断旧模型从未提及该 ID']));
const invHead=10+br.length,oldHead=invHead+bi.length+4;
setup(blind,bw,oldHead+histories.length+2,'独立盲核原始证据与历史分类');blind.tabColor='#8EA6BD';
note(blind,3,'两位新上下文助手独立目视审查；未见旧分类或 VLM 输出。不是人工标注，共同模型偏差仍可能存在。','K');
note(blind,4,'原始可见依据和不确定性保留。分歧不仲裁；原始英文枚举与完整字段见对应 JSON。','K');
table(blind,6,['核验','审查者','场景','帧','目标 ID','编号','绑定','类别 / 范围','可见依据原文','不确定性原文','完整 JSON 定位'],br,'BlindVerification',bw);
note(blind,invHead-1,'盲审扫描原始候选：与不带提示的 API 扫描分开；两份 null 记录不自动视为同一物体。','K');
table(blind,invHead,['扫描','审查者','场景','帧','候选 ID','编号','绑定','类别 / 范围','位置及可见依据原文','不确定性原文','完整 JSON 定位'],bi,'BlindInventories',bw);
note(blind,oldHead-1,'历史分类仅展示：一行是旧表中完全相同 ID/帧的一条观测。未提供给本轮核验模型。','K');
table(blind,oldHead,['核验','场景','帧','目标 ID','旧调用','旧观察索引','旧类别','旧范围','旧可见依据原文','旧未决原文','使用限制'],histories,'HistoricalClaims',bw);
blind.freezePanes.freezeRows(6);blind.freezePanes.freezeColumns(2);

// Protocol and provenance are sufficient to understand the record grain and limits.
const pw=[220,960];
const protocolRows=[
 ['研究用途','从既有失败案例中有目的地选择的开发样本。12 条目标 ID/帧核验与 3 个独立单帧扫描；不作人群准确率、数据集召回率或泛化结论。'],
 ['输入与盲法','仅原始单帧、目标 ID（核验才有）、原问题及通用规则。未输入历史分类、旧解释、参考计数、选样层或其他帧观测。'],
 ['双审参照','两位新上下文助手的目视审查，不是人工真值。阶段标签一致才形成暂定共识；分歧保留，不使用 API 输出裁决。两位扫描审查者看过目标 ID 检查表。'],
 ['绑定保留','ID 可读，编号与一个物体绑定清楚，且可见结构支持椅子。'],
 ['绑定排除','目标 ID 在帧中不存在；或 ID 可读、绑定清楚但类别为非椅子。读不清/有歧义不能当作可靠排除。'],
 ['绑定未决','未满足保留或排除规则的其他情形。绑定和类别结论不能替代题目范围判断。'],
 ['计数资格','排除绑定或已保留椅子且 scope=no：排除。仅 retained + scope=yes 且无 concrete_count_relevant 才是可纳入观测，其他待定。'],
 ['不确定性处理','与范围无关、或无可见支持的画外泛泛疑问，单独出现时不阻止可纳入观测；具体且影响计数/范围的问题保持待定。'],
 ['独立扫描','3 个独立新请求，无目标 ID 或旧候选清单。推理完成后才逐一对照冻结旧 C2/C4 表。'],
 ['缺行与补漏','缺少同 ID/帧的一行仅为候选表缺口。分清其他帧已知 ID、旧正文提及、当前可见绑定与类别。已知 ID 在新帧出现不能称为全场景新增对象。'],
 ['null 与模糊绑定','null 不自动匹配，不算补漏成功。投影 ID 不具备实例分割级归属；重复 ID 也不能自动确认物体数量。'],
 ['完整场景限制','单帧观测门槛不是全问题拒答规则，也不证明覆盖全部物体。不输出新场景计数、原计数精确匹配率或完整场景准确率。'],
 ['样本诊断口径','V01–V04 的保留数为预定 4 条清楚候选诊断；旧错误排除只统计旧表相同 ID/帧的 chair 声称且双审绑定共识为排除。V06 额外探针与 V11 非椅对照单列。'],
 ['API 预算','最多 15 次 HTTP 尝试，每个 cell 一次；失败或中断也占预算。无自动重试、不复用旧响应。'],
 ['解析与字段校验','接受完整 JSON 或单个完整 JSON 代码块；数字 ID 规范为数字字符串。解析后仍检查字段完整性及一致性，不语义纠错；字段规则不符不重试。'],
 ['模型与生成',`${plan.model}；temperature=${plan.generation.temperature}；max_tokens=${plan.generation.max_tokens}；enable_thinking=${plan.generation.enable_thinking}。模型别名可能随供应商更新。`],
 ['费用口径','北京公开价，输入不超过 32K 时输入 1 元/百万、输出 10 元/百万；不计缓存优惠。实际账单、免费额度及折扣未知。'],
 ['价格来源',`${plan.pricing.source}（核验日期 ${plan.pricing.checked_date}）`],
 ['冻结时间（UTC）',plan.frozen_at],['双审冻结时间（UTC）',reference.frozen_at],['结果生成时间（UTC）',data.generated_at],
 ['计划 SHA256',data.plan_sha256],['双审参照 SHA256',plan.reference_sha256],['旧表 SHA256',plan.baseline_sha256],['实验代码 SHA256',plan.code_sha256],['传输代码 SHA256',plan.transport_sha256],
 ['完整证据文件','analysis.json：解析结果、比较、摘要及每条调用。ledger.json：原始模型响应与用量。reference_frozen.json / blind_a.json / blind_b.json：两份原始目视依据。plan.json / requests/*.json：冻结协议与输入。baseline_private.json：旧表，仅供事后对照。'],
 ['工作簿转换','将 JSON 标签翻译为中文、嵌套证据展成行。英文枚举、完整字段、原始输出及哈希以原 JSON 为准。费用使用本簿公式重算；未决和缺失不填零。'],
 ['更新边界','仅从完成的 analysis.json 重跑工作簿脚本。工作簿不会发起 API、修改实验 JSON 或重新裁决双审分歧。'],
];
setup(protocol,pw,protocolRows.length+7,'冻结协议与解释限制');protocol.tabColor='#8996A5';
table(protocol,5,['项目','定义 / 来源'],protocolRows,'FrozenProtocol',pw);protocol.freezePanes.freezeRows(5);

// Concise headline results, with denominators and full cross-tab including unresolved.
const mw=[270,120,120,120,120,120,210,280];
setup(main,mw,44,'对象级核验诊断：本轮尚未通过完整验收');main.tabColor=blue;
note(main,3,'12 条核验 + 3 个独立扫描。开发样本、助手独立盲核暂定参照；未经人工确认。','H');
note(main,4,'本轮不产生完整场景计数、完整场景准确率或数据集召回率。','H');
const summaryRows=[['目标核验数',12,'条'],['独立扫描数',3,'帧'],['实际 API 尝试',null,'次，预算上限 15'],['API 成功',null,'次 / 15'],['字段校验通过',null,'次 / 15'],['公开价估算',null,'元，实际账单未知'],['目标核验费用',null,'元'],['独立扫描费用',null,'元']];
table(main,6,['指标','结果','单位 / 分母'],summaryRows,'ExperimentOverview',mw.slice(0,3));
fx(main,'B9','=COUNTIFS(\'API用量费用\'!C10:C24,"是")');fx(main,'B10','=COUNTIFS(\'API用量费用\'!D10:D24,"成功")');fx(main,'B11','=COUNTIFS(\'API用量费用\'!E10:E24,"通过")');fx(main,'B12',"='API用量费用'!L26");
fx(main,'B13','=IF(COUNT(\'12条核验\'!M7:M18)=12,SUM(\'12条核验\'!M7:M18),"n.a.")');fx(main,'B14','=IF(COUNT(\'独立扫描\'!J7:J9)=3,SUM(\'独立扫描\'!J7:J9),"n.a.")');main.getRange('B12:B14').setNumberFormat(costFmt);
const diagnostics=[['预定清楚候选保留',data.summary.clear_cohort_retained,data.summary.clear_cohort_n,'V01–V04；不是数据集召回率'],['双审共识椅子被保留',data.summary.consensus_chairs_retained,data.summary.consensus_chair_n,'参照为助手目视，不是人工真值'],['历史共识错误被排除',data.summary.historic_consensus_errors_rejected,data.summary.historic_consensus_error_n,`仅精确旧 ID/帧 chair 声称：${data.summary.historic_consensus_error_ids.join(', ')||'无'}`],['双审未决仍为未决',data.summary.unresolved_reference_preserved,data.summary.unresolved_reference_n,'同时查看其余未决被保留/排除的条目']];
main.getRange('E6:H6').values=[['样本诊断','数量','分母','口径']];header(main,6,'H');main.getRange('D6').format.fill='#FFFFFF';main.getRange('E7:H10').values=diagnostics;main.getRange('E7:H10').format={wrapText:true,verticalAlignment:'top'};fit(main,summaryRows.map((r,i)=>i<4?[...r,'',...diagnostics[i]]:[...r,'','','','','']),7,mw,36);
note(main,16,`双审未决却被 API 保留：${data.summary.unresolved_reference_promoted_to_chair.join(', ')||'无'}。双审未决被 API 排除：${data.summary.unresolved_reference_rejected.join(', ')||'无'}。`,'H');
note(main,15,`冻结字段校验：核验 ${data.summary.verification_schema_valid}/12；扫描 ${validInventoryN}/3。15 份响应均能解析 JSON；失败来自字段或一致性约束。`,'H');
const outcomes=['保留','排除','未决','双审分歧'];
table(main,18,['双审绑定共识','API 保留','API 排除','API 未决','API 失败或无效','共识条数'],outcomes.map(x=>[x,null,null,null,null,null]),'DecisionCrossTab',mw.slice(0,6));
for(let i=0;i<4;i++){const row=19+i;for(const [c,label] of [['B','保留'],['C','排除'],['D','未决'],['E','失败或无效']])fx(main,`${c}${row}`,`=COUNTIFS('12条核验'!$K$7:$K$18,$A${row},'12条核验'!$I$7:$I$18,"${label}")`);fx(main,`F${row}`,`=SUM(B${row}:E${row})`);}
val(main,'A23','全部 12 条');for(const c of ['B','C','D','E','F'])fx(main,`${c}23`,`=SUM(${c}19:${c}22)`);main.getRange('A23:F23').format.font.bold=true;statusColors(main,'A19:A22');
note(main,25,'全部核验结论均保留在分布与交叉表中，不把未决或分歧从分母删除。','H');
const addedChair=data.summary.added_provisional_chair_rows_unique,addedScope=data.summary.added_provisional_in_scope_rows_unique;
const scanSummary=validInventoryN===3?[['暂定补充椅子观察证据',addedChair.length,addedChair.map(x=>x.join(' / ')).join('\n')||'无'],['暂定补充范围内观察证据',addedScope.length,addedScope.map(x=>x.join(' / ')).join('\n')||'无']]:[['暂定补充椅子观察证据','不可评估',`有效扫描 ${validInventoryN}/3；未通过冻结校验不等于零遗漏`],['暂定补充范围内观察证据','不可评估','原始候选仅诊断，不计成功']];
table(main,28,['独立扫描对照结果','唯一扫描/ID 数','对应扫描 / ID'],scanSummary,'InventoryDiagnostics',mw.slice(0,3));
statusColors(main,'B29:B30');statusColors(scan,'E7:I9');statusColors(compare,`K8:L${7+cm.length}`);
note(main,32,validInventoryN===3?'上表按扫描 / ID 去重，不是新物理对象数。同 ID 在旧表其他帧出现时，不能称为全场景新增。':`三次扫描 HTTP 成功但冻结校验仅 ${validInventoryN}/3 通过。正式补漏分析不可评估，不能记为零遗漏或补漏成功。`,'H');
note(main,33,'双审均清楚椅、范围内共识、旧表缺行是不同门槛；null 或模糊绑定不自动算成功。','H');
val(main,'A36','阅读结论时需要保留的限制');main.getRange('A36').format.font.bold=true;
const limits=['V02 / ID59 保持未决：预定清楚候选只保留 3/4，不能称为全保留。','V06 / ID26 被保留，但原文以邻近的 ID2 椅子作为绑定依据，未解决投影归属问题。','V09 / ID9 原文为 absent，但三段证据为空，违反冻结字段规则；不计为成功排除。','I03 / ID12 与 ID23 分列为椅子，可能重复描述同一可见椅体；扫描记录不计成功。','双审分歧保留，且助手共识不是人工真值。完整原文与字段保留在 JSON。'];
limits.forEach((x,i)=>note(main,37+i,x,'H'));

// Reconciliation and mutable-rate/blank/zero checks, restored before export.
const expectedCost=r=>r.input_tokens!=null&&r.output_tokens!=null&&r.input_tokens<=32000?(r.input_tokens*plan.pricing.input_cny_per_million+r.output_tokens*plan.pricing.output_cny_per_million)/1e6:null;
calls.forEach((r,i)=>{const expected=expectedCost(r),actual=scalar(usage,`L${10+i}`);if(expected==null){if(actual!=='n.a.')throw new Error('Missing cost became numeric');}else close(actual,expected,`${r.cell_id} fee`);});
close(scalar(main,'B9'),data.summary.api_attempts,'API attempts');close(scalar(main,'B10'),data.summary.api_ok,'API successes');close(scalar(main,'B11'),data.summary.schema_valid,'schema valid');close(scalar(main,'F23'),12,'cross-tab includes all 12');
if(!data.summary.missing_usage_n)close(scalar(main,'B12'),data.summary.total_estimated_cny_uncached,'total fee');
for(const r of data.summary.decision_cross_tab){const ri=outcomes.indexOf(zh(r.reference))+19,ci={retained:'B',rejected:'C',unresolved:'D',invalid_or_failed:'E'}[r.api];close(scalar(main,`${ci}${ri}`),r.n,'decision cross-tab');}
const test=calls.findIndex(r=>expectedCost(r)!=null);
if(test>=0){const row=test+10,original=scalar(usage,`G${row}`),rate=scalar(usage,'B5'),originalFee=scalar(usage,`L${row}`);val(usage,'B5',rate*2);close(scalar(usage,`L${row}`),originalFee+original*rate/1e6,'rate recalculation');val(usage,'B5',rate);val(usage,`G${row}`,0);close(scalar(usage,`L${row}`),scalar(usage,`H${row}`)*scalar(usage,'D5')/1e6,'zero tokens preserved');val(usage,`G${row}`,null);if(scalar(usage,`L${row}`)!=='n.a.'||scalar(usage,'L26')!=='n.a.')throw new Error('Missing input must not silently become zero');val(usage,`G${row}`,original);}
wb.recalculate();
const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:60},summary:'final formula error scan'});
const checks=await wb.inspect({kind:'table',range:'概览!A6:C14',include:'values,formulas',tableMaxRows:9,tableMaxCols:3,maxChars:5000});
await fs.writeFile(path.join(dir,'formula_qa.txt'),`${errors.ndjson}\n${checks.ndjson}`);
const previews=[['概览','A1:H33','overview'],['概览','A35:H42','overview_findings'],['12条核验','A1:N20','verification'],['12条核验','A23:N28','stage_comparison'],['独立扫描',`A1:L${Math.min(18,14+cr.length)}`,'inventory'],['同帧旧表对照',`A1:M${Math.min(14,7+cm.length)}`,'old_table_comparison'],['独立盲核证据','A1:K10','blind_evidence'],['独立盲核证据',`A${oldHead-1}:K${Math.min(oldHead+5,oldHead+histories.length)}`,'historical_claims'],['API用量费用','A1:L28','usage'],['冻结协议','A1:B17','protocol']];
for(const [sheetName,range,name] of previews){if(process.argv.includes('--verification-only')&&name!=='verification')continue;const blob=await wb.render({sheetName,range,scale:1,format:'png'});await fs.writeFile(path.join(dir,`${name}.png`),new Uint8Array(await blob.arrayBuffer()));}
const target=path.join(out,'object_verification.xlsx');const exported=await SpreadsheetFile.exportXlsx(wb);await exported.save(target);
const reopened=await SpreadsheetFile.importXlsx(await FileBlob.load(target));
await fs.rename(`${target}.inspect.ndjson`,path.join(dir,'export_inspect.ndjson')).catch(e=>{if(e.code!=='ENOENT')throw e;});
const reMain=reopened.worksheets.getItem('概览');close(scalar(reMain,'B9'),data.summary.api_attempts,'reopened attempts');close(scalar(reMain,'F23'),12,'reopened all outcomes');
if(!data.summary.missing_usage_n)close(scalar(reMain,'B12'),data.summary.total_estimated_cny_uncached,'reopened total fee');
for(const name of names){const s=reopened.worksheets.getItem(name);if(s.tables.items.length!==sheets[name].tables.items.length)throw new Error(`Lost native table: ${name}`);}
observations.forEach((r,i)=>{const s=reopened.worksheets.getItem('12条核验');if(scalar(s,`I${7+i}`)!==zh(r.binding_decision)||scalar(s,`J${7+i}`)!==zh(r.count_eligibility))throw new Error('Reopened binding/scope mismatch');});
const sourceHashes={};for(const name of ['analysis.json','plan.json','reference_frozen.json'])sourceHashes[name]=crypto.createHash('sha256').update(await fs.readFile(path.join(out,name))).digest('hex');
const qa={output:target,source_hashes:sourceHashes,sheet_count:names.length,verification_count:observations.length,inventory_count:inventories.length,call_count:calls.length,stage_rows:stages.length,inventory_candidates:cr.length,old_table_comparisons:cm.length,blind_verification_rows:br.length,blind_inventory_rows:bi.length,historical_rows:histories.length,total_estimated_cny:scalar(main,'B12'),formula_error_scan:errors.ndjson,rate_change_test:test>=0?'passed':'not applicable',blank_zero_test:test>=0?'passed':'not applicable',reopen:'passed',calculation_engine:'artifact-tool',native_excel_engine:'not run',rendered:previews.map(x=>`${x[2]}.png`),visual_review:'pending external image review'};
await fs.writeFile(path.join(dir,'qa_summary.json'),JSON.stringify(qa,null,2));
console.log(JSON.stringify(qa,null,2));
