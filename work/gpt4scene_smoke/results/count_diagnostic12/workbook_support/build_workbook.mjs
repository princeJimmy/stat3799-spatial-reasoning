import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Workbook, SpreadsheetFile, FileBlob} from '@oai/artifact-tool';

const dir = path.dirname(fileURLToPath(import.meta.url));
const out = path.dirname(dir);
const data = JSON.parse(await fs.readFile(path.join(out, 'comparison.json'), 'utf8'));
const rows = [...data.rows].sort((a,b)=>a.qid-b.qid || a.condition.localeCompare(b.condition));
if(rows.length !== 12 || new Set(rows.map(r=>r.cell_id)).size !== 12) throw new Error('Expected 12 distinct condition records');
if(new Set(rows.map(r=>r.scene_id)).size !== 3 || new Set(rows.map(r=>r.qid)).size !== 3) throw new Error('Expected 3 questions and scenes');
if(data.api_attempts>12) throw new Error('Call budget exceeded');
const wb = Workbook.create();
const main = wb.worksheets.add('四条件结果');
const audit = wb.worksheets.add('离线证据');
const model = wb.worksheets.add('模型对象证据');
const ink='#172B4D', blue='#244A73', pale='#F2F6FA', muted='#52657A';
const col=n=>{let s=''; for(n++;n;n=Math.floor((n-1)/26)) s=String.fromCharCode(65+(n-1)%26)+s; return s;};
const value=(s,c,v)=>{s.getRange(c).values=[[v??null]];};
const formula=(s,c,v)=>{s.getRange(c).formulas=[[v]];};
const scalar=(s,c)=>s.getRange(c).values[0][0];
const string=v=>v==null?'':typeof v==='string'?v:JSON.stringify(v);
const readable=v=>{
  if(v==null) return '';
  if(typeof v==='string') return v;
  if(Array.isArray(v)) return v.map(readable).join('\n');
  return Object.entries(v).map(([k,x])=>`${k}: ${readable(x)}`).join('\n');
};
const widths=(s,w,n)=>w.forEach((x,i)=>{s.getRange(`${col(i)}1:${col(i)}${n}`).format.columnWidthPx=x;});
const base=(s,range)=>{
  s.showGridLines=false;
  s.getRange(range).format={font:{name:'Arial',size:10,color:ink},verticalAlignment:'center',rowHeight:25};
};
const title=(s,t,last)=>{
  value(s,'A2',t); s.getRange('A2').format.font={name:'Arial',size:15,bold:true,color:ink};
  s.getRange(`A2:${last}2`).format.borders={bottom:{style:'thin',color:blue}};
};
const head=(s,r)=>{s.getRange(r).format={fill:blue,font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},horizontalAlignment:'center',verticalAlignment:'center',wrapText:true,rowHeight:44,borders:{insideVertical:{style:'thin',color:'#FFFFFF'}}};};
const band=(s,first,last,c)=>{for(let r=first;r<=last;r++) if((r-first)%2) s.getRange(`A${r}:${c}${r}`).format.fill=pale;};
const table=(s,range,name,first,last,c)=>{s.tables.add(range,true,name); s.getRange(`A${first}:${c}${last}`).format.fill='#FFFFFF';band(s,first,last,c);head(s,`A${first-1}:${c}${first-1}`);};
const note=(s,c,t)=>{value(s,c,t);s.getRange(c).format.font={name:'Arial',size:10,color:muted,italic:true};};
const rowsFit=(s,matrix,start,ws,min=36)=>{
  matrix.forEach((row,i)=>{
    const lines=row.map((x,j)=>readable(x).split('\n').reduce((n,line)=>n+Math.max(1,Math.ceil([...line].reduce((a,ch)=>a+(ch.charCodeAt(0)>255?1:0.52),0)/Math.max(8,(ws[j]-14)/13))),0));
    s.getRange(`A${start+i}:${col(ws.length-1)}${start+i}`).format.rowHeight=Math.max(min,Math.max(...lines)*13+10);
  });
};
const fmtCost='0.000000;[Red]-0.000000;0.000000';
const statusText=r=>r.schema_error||readable(r.api_error)||r.exception_class||'';
const statusLabel=s=>({resolved:'总数可用',unresolved:'未决',abstained_or_invalid_count:'未给出有效总数',invalid_evidence_schema:'格式不符',api_failure:'API 失败'}[s]??s);

// One source row per API attempt; all live fees reference these two price cells.
base(main,'A1:AC57');main.tabColor=blue;
const mw=[65,130,78,82,110,75,90,100,185,85,85,105,100,100,100,100,100,100,105,115,135,140,170,440,330,280,430,420,310];
widths(main,mw,57);title(main,'空间计数：三题四条件诊断','M');
note(main,'A3','同一 8 帧、同一排列与标签。256 / 512 为每格像素。每条件仅调用一次，不含 BEV。');
note(main,'A4','未决时 confirmed_count 仅表示模型记录中无冲突的已纳入 ID 数，不能当作最终数量或完整对象集合。');
main.getRange('A6:M6').values=[['条件','题数','API 成功','最终数可用','正确题数','正确 / 全部','未决或无效','API 失败','MAE（已解）','输入 tokens','输出 tokens','费用（CNY）','总耗时（秒）']];
for(let i=0;i<4;i++) {
  const r=i+7,c=`C${i+1}`;
  value(main,`A${r}`,c);
  formula(main,`B${r}`,`=COUNTIFS($C$16:$C$27,A${r})`);
  formula(main,`C${r}`,`=COUNTIFS($C$16:$C$27,A${r},$U$16:$U$27,"ok")`);
  formula(main,`D${r}`,`=COUNTIFS($C$16:$C$27,A${r},$I$16:$I$27,"总数可用")`);
  formula(main,`E${r}`,`=COUNTIFS($C$16:$C$27,A${r},$J$16:$J$27,1)`);
  formula(main,`F${r}`,`=E${r}/B${r}`);
  formula(main,`G${r}`,`=C${r}-D${r}`);
  formula(main,`H${r}`,`=B${r}-C${r}`);
  formula(main,`I${r}`,`=IF(D${r}=0,"n.a.",SUMIFS($K$16:$K$27,$C$16:$C$27,A${r})/D${r})`);
  for(const [dest,src] of [['J','M'],['K','N'],['L','T'],['M','S']]) formula(main,`${dest}${r}`,`=IF(COUNTIFS($C$16:$C$27,A${r},$${src}$16:$${src}$27,">=0")=B${r},SUMIFS($${src}$16:$${src}$27,$C$16:$C$27,A${r}),"n.a.")`);
}
head(main,'A6:M6');band(main,7,10,'M');main.getRange('B7:M10').format.horizontalAlignment='right';main.getRange('F7:F10').setNumberFormat('0.0%');main.getRange('I7:I10').setNumberFormat('0.000');main.getRange('L7:L10').setNumberFormat(fmtCost);main.getRange('M7:M10').setNumberFormat('0.000');
note(main,'A12','C1：256 直接计数。C2：256 枚举后合并。C3：512 直接计数。C4：512 枚举后合并。');
note(main,'A13','直接计数的“最终数可用”仅表示答案可解析。枚举条件还要求模型声明覆盖完整、范围无歧义且没有未决项。');
note(main,'A14','三题均为上一轮失败例，用于诊断和选方法。MAE 只计算已解题，须同时看未决率，不能单独横比。');
const headers=['问题ID','场景','条件','每格像素','回答方式','参考计数','严格最终数','严格已确认ID数','严格状态','正确（0/1）','绝对误差','未决项数','输入 tokens','输出 tokens','图像 tokens','文本 tokens','缓存 tokens','总 tokens','耗时（秒）','估算费用（CNY）','API 状态','返回模型','原始简答/模式','范围解释','覆盖声明/未决','Response ID','原始输出来源','问题','错误说明'];
main.getRange('A15:AC15').values=[headers];
main.getRange('A16:AC27').values=rows.map(r=>[
  r.qid,r.scene_id,r.condition,r.size,r.mode==='direct'?'直接计数':'对象枚举',r.reference_count,r.prediction,r.confirmed_count,statusLabel(r.analysis_status),null,null,
  r.aggregation?.unresolved_count??(r.unresolved===null?null:r.unresolved?1:0),r.input_tokens,r.output_tokens,r.image_tokens,r.text_tokens,r.cached_tokens,r.total_tokens,r.elapsed_seconds,null,r.status,r.returned_model,
  r.mode==='direct'?r.raw_answer:'JSON 对象证据，见模型对象证据表',readable(r.aggregation?.scope),readable(r.aggregation?.coverage),r.response_id,
  `ledger.json → records.${r.cell_id}.raw_answer`,r.question,statusText(r)
]);
formula(main,'J16','=IF(U16<>"ok","未完成",IF(ISNUMBER(G16),IF(G16=F16,1,0),"未决"))');main.getRange('J16:J27').fillDown();
formula(main,'K16','=IF(ISNUMBER(G16),ABS(G16-F16),"n.a.")');main.getRange('K16:K27').fillDown();
formula(main,'T16','=IF(AND(ISNUMBER(M16),ISNUMBER(N16)),(M16*$B$35+N16*$D$35)/1000000,"n.a.")');main.getRange('T16:T27').fillDown();
table(main,'A15:AC27','DiagnosticCalls',16,27,'AC');main.getRange('A16:AC27').format.verticalAlignment='top';main.getRange('I16:I27').format.wrapText=true;main.getRange('U16:AC27').format.wrapText=true;main.getRange('A16:AC27').format.rowHeight=70;
main.getRange('A16:A27').setNumberFormat('0');main.getRange('D16:H27').setNumberFormat('0');main.getRange('J16:R27').setNumberFormat('#,##0');main.getRange('S16:S29').setNumberFormat('0.000');main.getRange('T16:T29').setNumberFormat(fmtCost);main.getRange('F16:T29').format.horizontalAlignment='right';
main.getRange('I16:I27').format.horizontalAlignment='left';
// Long scope text needs to remain available without hiding it behind adjacent cells.
rowsFit(main,rows.map(r=>[r.qid,r.scene_id,r.condition,r.size,r.mode,r.reference_count,r.prediction,r.confirmed_count,statusLabel(r.analysis_status),'','','',r.input_tokens,r.output_tokens,r.image_tokens,r.text_tokens,r.cached_tokens,r.total_tokens,r.elapsed_seconds,'',r.status,r.returned_model,r.mode==='direct'?r.raw_answer:'JSON 对象证据',readable(r.aggregation?.scope),readable(r.aggregation?.coverage),r.response_id,`ledger.json → records.${r.cell_id}.raw_answer`,r.question,statusText(r)]),16,mw,42);
value(main,'A29','本轮完整成本');for(const c of ['M','N','O','P','Q','R','S','T']) formula(main,`${c}29`,`=IF(COUNT(${c}16:${c}27)=ROWS(${c}16:${c}27),SUM(${c}16:${c}27),"n.a.")`);
main.getRange('A29:AC29').format={fill:'#E6EDF5',font:{name:'Arial',size:10,bold:true,color:ink},borders:{top:{style:'thin',color:blue}}};
note(main,'A31','未决项数：枚举条件为聚合程序未决条目数；直接条件的 UNKNOWN / 无效数量记 1 项。未决不自动等于错误。');
note(main,'A32','“已确认”是模型记录内部一致，不代表对象已经人工或几何验证。对象 ID 的误读、错配和漏列仍可导致虚假确定性。');
note(main,'A33','枚举方案同时改变提示方式、输出长度与聚合规则，本轮不能把效果单独归因于 Python 去重。');
value(main,'A35','输入价 CNY/百万');value(main,'B35',data.pricing.input_per_million);value(main,'C35','输出价 CNY/百万');value(main,'D35',data.pricing.output_per_million);
main.getRange('A35:D35').format.wrapText=true;main.getRange('A35:D35').format.rowHeight=44;
for(const c of ['B35','D35']) main.getRange(c).format={fill:'#FFF2CC',numberFormat:'0.00',horizontalAlignment:'right'};
note(main,'A36',`价格来源：${data.pricing.source}；核对日期 ${data.pricing.checked_date}。北京地域，输入 ≤32K，按未缓存标价估算。`);
note(main,'A37','图像 tokens 已包含在输入 tokens 内，不重复计价。费用包含全部 API 尝试的已知用量；实际扣费受免费额度和折扣影响。');
note(main,'A38',`模型：${data.model}。生成参数：${JSON.stringify(data.generation)}。`);
note(main,'A39','数据来源：comparison.json / ledger.json；离线记录只用于审查，未作为模型输入。');
note(main,'A40',`计划 SHA256：${data.plan_sha256}`);
note(main,'A41','本轮采用独立固定配置并重新运行四条件；不复用上一轮简答。模型别名可能随供应商更新，每条件单次采样。');
note(main,'A42','补充解析在看到帧标签格式问题后增加，仅剥离合法帧名的固定 Frame 前缀，不修改主结果或再次调用 API。');
const supplementalRows=rows.filter(r=>r.mode==='evidence');
main.getRange('A44:M44').values=[['问题ID','场景','条件','严格状态','严格最终数','补充状态','补充最终数','补充已确认ID数','补充未决项数','剥前缀次数','补充正确','补充绝对误差','补充规则']];
main.getRange('A45:M50').values=supplementalRows.map(r=>[
  r.qid,r.scene_id,r.condition,statusLabel(r.analysis_status),r.prediction,statusLabel(r.supplemental?.analysis_status??'未解析'),r.supplemental?.prediction,
  r.supplemental?.aggregation?.confirmed_count,r.supplemental?.aggregation?.unresolved_count,r.supplemental?.changes?.length??0,null,null,r.supplemental?.rule
]);
for(let i=0;i<6;i++){
  const n=i+45;
  formula(main,`K${n}`,`=IF(ISNUMBER(G${n}),IF(G${n}=INDEX($F$16:$F$27,MATCH(A${n},$A$16:$A$27,0)),1,0),"未决")`);
  formula(main,`L${n}`,`=IF(ISNUMBER(G${n}),ABS(G${n}-INDEX($F$16:$F$27,MATCH(A${n},$A$16:$A$27,0))),"n.a.")`);
}
head(main,'A44:M44');band(main,45,50,'M');main.getRange('A45:M50').format.rowHeight=36;main.getRange('D45:F50').format.wrapText=true;main.getRange('M45:M50').format.wrapText=true;main.getRange('E45:L50').setNumberFormat('0');main.getRange('G45:L50').format.horizontalAlignment='right';
main.getRange('A53:I53').values=[['补充条件','题数','可解析','需规范格式','最终数可用','正确题数','正确 / 全部','未决或无效','MAE（已解）']];
for(let i=0;i<2;i++){
  const n=i+54,c=i===0?'C2':'C4';value(main,`A${n}`,c);
  formula(main,`B${n}`,`=COUNTIFS($C$45:$C$50,A${n})`);
  formula(main,`C${n}`,`=COUNTIFS($C$45:$C$50,A${n},$F$45:$F$50,"总数可用")+COUNTIFS($C$45:$C$50,A${n},$F$45:$F$50,"未决")`);
  formula(main,`D${n}`,`=COUNTIFS($C$45:$C$50,A${n},$J$45:$J$50,">0")`);
  formula(main,`E${n}`,`=COUNTIFS($C$45:$C$50,A${n},$F$45:$F$50,"总数可用")`);
  formula(main,`F${n}`,`=COUNTIFS($C$45:$C$50,A${n},$K$45:$K$50,1)`);
  formula(main,`G${n}`,`=F${n}/B${n}`);
  formula(main,`H${n}`,`=B${n}-E${n}`);
  formula(main,`I${n}`,`=IF(E${n}=0,"n.a.",SUMIFS($L$45:$L$50,$C$45:$C$50,A${n})/E${n})`);
}
head(main,'A53:I53');band(main,54,55,'I');main.getRange('B54:I55').format.horizontalAlignment='right';main.getRange('G54:G55').setNumberFormat('0.0%');main.getRange('I54:I55').setNumberFormat('0.000');
note(main,'A57','补充解析来源：protocol_deviation.json。此表为事后兼容性诊断，不替代上方预先冻结的严格协议结果。');
for(const x of ['J16:J27']) main.getRange(x).conditionalFormats.add('cellIs',{operator:'equal',formula:0,format:{fill:'#FCE4D6',font:{color:'#9C3D10'}}});
main.getRange('I16:I27').conditionalFormats.add('cellIs',{operator:'notEqual',formula:'"总数可用"',format:{fill:'#FFF2CC',font:{color:'#7F6000'}}});
main.freezePanes.freezeRows(15);main.freezePanes.freezeColumns(3);

// Offline observations are diagnostic source records, not gold labels or API inputs.
const audits=data.offline_audits;
const observations=audits.flatMap(a=>a.observations.map(o=>({a,o})));
const auditEnd=15+observations.length;
base(audit,`A1:L${auditEnd+3}`);audit.tabColor='#8EA6BD';
const aw=[65,130,110,170,380,300,300,180,450,450,450,450];widths(audit,aw,auditEnd+3);title(audit,'三题离线视觉审查','J');
note(audit,'A3','助手目视审查，未经人工确认。未查看参考答案与历史模型回答；以下对象集合不输入自动推理。');
note(audit,'A4','原图指公开数据中的原始尺寸标记帧。可读数字不等于类别可靠，重复对象与完整覆盖分开判断。');
audit.getRange('A6:L6').values=[['问题ID','场景','问题','拼图充分性','原图充分性','范围判断','重复关系','审查者/人工确认','主要限制','原始记录来源','原始尺寸说明','保留说明']];
const scopeBrief={scene0011_00:'深色长桌是参考候选，标记 23 有投影落点偏移。left 缺少固定相机或场景方向。沿墙工作台应区分。八帧没有完整围桌覆盖。',scene0251_00:'木桌 6 直接伴随椅 3、4，但另有矩形桌 10。纳入判断以桌 6 为前提。门外办公椅区域不据此纳入。',scene0353_00:'范围为门内房间，不扩展到门外。2、59 结构可辨；27 受橙布遮挡，7 类别未决，5 是排除的沙发。'};
const duplicateBrief=a=>Array.isArray(a.duplicates)?a.duplicates.map(d=>`${d.object_id??'无ID'}：${d.frames.join(', ')}\n${d.basis}`).join('\n'):a.duplicates.supported_repeated_ids.map(d=>`${d.object_id}：${d.frames.join(', ')}\n${d.basis}`).join('\n')+'\n未编号或重叠区域不能唯一对应，不按出现次数相加。';
const overview=audits.map(a=>[a.qid,a.scene_id,a.question,a.input_sufficiency_montage.assessment,a.input_sufficiency_original.assessment,scopeBrief[a.scene_id],duplicateBrief(a),'助手目视\n人工确认：否','审查未证明画外没有对象。ID 字形清晰与 ID 所属对象清晰是不同问题。完整限制保留在原始记录。',`offline_${a.scene_id}.json`,'原图为原始尺寸的带标记帧；标记可能遮挡局部或投影到其他表面。', '不把未决物体凑入参考数量。未看到不代表不存在。']);
audit.getRange('A7:L9').values=overview;head(audit,'A6:L6');band(audit,7,9,'L');audit.getRange('C7:L9').format.wrapText=true;audit.getRange('A7:L9').format.verticalAlignment='top';rowsFit(audit,overview,7,aw,100);
note(audit,'A11','下表保留每个候选对象的可见依据、ID 可读性和未决说明；纳入状态遵循审查记录原文。');
audit.getRange('A14:L14').values=[['问题ID','场景','对象 ID','出现帧','对象描述','256 拼图 ID 可读性','原图 ID 可读性','纳入题目范围','可见依据','未决问题','原始记录来源','审查状态']];
const audRows=observations.map(({a,o})=>[a.qid,a.scene_id,o.object_id??'未读清/无ID',readable(o.frames),o.object_description,readable(o.id_readability_montage),readable(o.id_readability_original),o.in_scope,o.visible_evidence,readable(o.unresolved),`offline_${a.scene_id}.json`,'助手目视，未人工确认']);
audit.getRange(`A15:L${14+audRows.length}`).values=audRows;table(audit,`A14:L${14+audRows.length}`,'OfflineObjects',15,14+audRows.length,'L');audit.getRange(`D15:L${14+audRows.length}`).format.wrapText=true;audit.getRange(`A15:L${14+audRows.length}`).format.verticalAlignment='top';rowsFit(audit,audRows,15,aw,70);audit.freezePanes.freezeRows(2);audit.freezePanes.freezeColumns(3);
const kitchenPost=JSON.parse(await fs.readFile(path.join(out,'posthoc_kitchen_review.json'),'utf8'));
const otherPost=JSON.parse(await fs.readFile(path.join(out,'posthoc_object_review_0251_0353.json'),'utf8'));
if(kitchenPost.human_confirmed||otherPost.human_confirmed)throw new Error('Update review status before presenting human-confirmed results');
const postHeader=audRows.length+18,postFirst=postHeader+1;
base(audit,`A${postHeader-2}:L${postFirst+2}`);widths(audit,aw,postFirst+2);
note(audit,`A${postHeader-2}`,'事后对象核验：已看到模型输出，未进入 API。与前述冻结审查分开，未修改输出、聚合、评分或调用预算。');
audit.getRange(`A${postHeader}:F${postHeader}`).values=[['问题ID','场景','审查阶段','人工确认','事后核验结论','记录来源']];
const postRows=[
  [70,'scene0011_00','事后目视','否','两次枚举使用了不同参考物（14 / 25）和不稳定的左侧解释，并声称在 1356 看到审查未支持的椅子。C4 的已确认 ID 12 仅代表响应内一致，不能证明桌左侧计数已解决。','posthoc_kitchen_review.json'],
  [2719,'scene0251_00','事后目视','否','两组均把椅 3、4 的三次可见观测合并为两个 ID，目标去重有视觉支持。C4 对范围外 27 和 16 的类别/位置有错误绑定。正确的目标子集不代表全部枚举证据都可靠。','posthoc_object_review_0251_0353.json'],
  [3424,'scene0353_00','事后目视','否','C2 的已确认集合含缺乏椅子证据的 8、26，且有错误的跨帧对应。C4 保留较可靠的 2、59，并将遮挡的 27 留作未决。它是可见子集，不能当作已验证的房间总数。','posthoc_object_review_0251_0353.json']
];
audit.getRange(`A${postFirst}:F${postFirst+2}`).values=postRows;head(audit,`A${postHeader}:F${postHeader}`);band(audit,postFirst,postFirst+2,'F');audit.getRange(`A${postFirst}:F${postFirst+2}`).format.verticalAlignment='top';audit.getRange(`C${postFirst}:F${postFirst+2}`).format.wrapText=true;rowsFit(audit,postRows,postFirst,aw.slice(0,6),60);

// Raw observations, ID groups, and unresolved items are different processing stages.
const evidenceRows=[];
for(const r of rows.filter(r=>r.mode==='evidence')) {
  const supplemental=!!r.supplemental?.aggregation,a=r.supplemental?.aggregation??r.aggregation;
  const origin=supplemental?'事后补充解析':'严格解析',changed=r.supplemental?.changes?.length??0;
  if(!a) {evidenceRows.push([r.cell_id,r.qid,r.condition,'无法解析',null,null,null,null,r.analysis_status,null,statusText(r),null,null,null,`ledger.json → records.${r.cell_id}.raw_answer`,origin,changed]);continue;}
  for(let index=0;index<a.raw_observations.length;index++){
    const o=a.raw_observations[index];
    evidenceRows.push([r.cell_id,r.qid,r.condition,'原始观测',o.object_id??'未读清',o.frame_id,o.category,o.in_scope,null,o.evidence,readable(o.unresolved),index,null,null,`ledger.json → records.${r.cell_id}.raw_answer`,origin,changed]);
  }
  const aggregationPath=`aggregations/${r.cell_id}${supplemental?'_supplemental':''}.json`;
  for(const g of a.groups) evidenceRows.push([r.cell_id,r.qid,r.condition,'ID 合并结果',g.object_id,g.frames.join(', '),null,null,g.decision,null,readable(g.reasons),g.observation_indices.join(', '),readable(a.scope),readable(a.coverage),aggregationPath,origin,changed]);
  for(const u of a.unresolved_items) evidenceRows.push([r.cell_id,r.qid,r.condition,'未决项',u.object_id??null,readable(u.frames),null,null,u.kind,null,readable(u),readable(u.observation_indices),null,null,aggregationPath,origin,changed]);
}
const me=7+evidenceRows.length;
const modelWidths=[125,70,70,125,90,130,100,100,145,480,480,130,410,340,440,150,110];
base(model,`A1:Q${me+2}`);widths(model,modelWidths,me+2);model.tabColor='#8EA6BD';title(model,'模型证据：观测、ID 合并与未决项','K');
note(model,'A3','原始观测一行对应一个物体的一帧观测；ID 合并结果按同一可读 ID 合并。观察索引从 0 开始。');
note(model,'A4','confirmed 表示记录内部无冲突且符合规则；excluded 为排除；unresolved 为未决，均未经独立物体核验。');
note(model,'A5','Python 不补造对象。未读清 ID、类别/范围冲突、范围歧义或覆盖不足均保留为未决；缺失观测不能靠去重恢复。');
note(model,'A6','有用的对象记录采用事后补充解析，原始观测保留 Frame 前缀。解析来源与剥前缀次数单列，未当作严格主结果。');
model.getRange('A7:Q7').values=[['调用ID','问题ID','条件','处理阶段','对象ID','帧 ID','模型类别','是否符合题意','合并决定/未决类型','模型可见依据','未决问题/合并原因','原始观察索引','模型范围声明','模型覆盖声明','原始输出来源','解析来源','剥前缀次数']];
model.getRange(`A8:Q${me}`).values=evidenceRows;table(model,`A7:Q${me}`,'ModelEvidence',8,me,'Q');model.getRange(`F8:Q${me}`).format.wrapText=true;model.getRange(`A8:Q${me}`).format.verticalAlignment='top';rowsFit(model,evidenceRows,8,modelWidths,28);model.freezePanes.freezeRows(7);model.freezePanes.freezeColumns(4);

// Verify all formulas against JSON, and test changes to rates plus blank/zero usage.
const close=(v,x,label)=>{if(typeof v!=='number'||Math.abs(v-x)>1e-9)throw new Error(`${label}: ${v} != ${x}`);};
const price=r=>(r.input_tokens*data.pricing.input_per_million+r.output_tokens*data.pricing.output_per_million)/1e6;
for(let i=0;i<rows.length;i++) {
  const r=rows[i],x=i+16;
  if(r.estimated_cny!=null) close(scalar(main,`T${x}`),price(r),`${r.cell_id} cost`);
  if(r.prediction!=null){close(scalar(main,`J${x}`),r.exact_match,`${r.cell_id} EM`);close(scalar(main,`K${x}`),r.absolute_error,`${r.cell_id} AE`);}
  else if(scalar(main,`G${x}`)!=null || scalar(main,`K${x}`)!=='n.a.') throw new Error('Unresolved final count must stay blank and MAE unavailable');
}
for(let i=0;i<4;i++){
  const s=data.summary[`C${i+1}`],r=i+7;
  close(scalar(main,`B${r}`),s.n,'summary n');close(scalar(main,`C${r}`),s.api_ok,'summary API');close(scalar(main,`D${r}`),s.resolved,'summary resolved');close(scalar(main,`E${r}`),s.correct,'summary correct');
  if(s.mae_resolved_only!=null)close(scalar(main,`I${r}`),s.mae_resolved_only,'summary MAE');
  if(!data.missing_usage)close(scalar(main,`L${r}`),s.estimated_cny,'summary cost');
}
for(let i=0;i<2;i++){
  const c=i===0?'C2':'C4',s=data.supplemental_summary[c],r=i+54;
  close(scalar(main,`B${r}`),s.n,'supplement n');close(scalar(main,`C${r}`),s.parsed,'supplement parsed');close(scalar(main,`D${r}`),s.format_normalized,'supplement normalized');close(scalar(main,`E${r}`),s.resolved,'supplement resolved');close(scalar(main,`F${r}`),s.correct,'supplement correct');close(scalar(main,`H${r}`),s.unresolved_or_invalid,'supplement unresolved');
}
const testIndex=rows.findIndex(r=>r.input_tokens!=null&&r.output_tokens!=null);
if(testIndex>=0){
  const n=testIndex+16,initial=scalar(main,`T${n}`),input=scalar(main,`M${n}`),inputRate=scalar(main,'B35');
  value(main,'B35',inputRate*2);close(scalar(main,`T${n}`),initial+input*inputRate/1e6,'rate change');value(main,'B35',inputRate);
  value(main,`M${n}`,0);close(scalar(main,`T${n}`),scalar(main,`N${n}`)*scalar(main,'D35')/1e6,'zero usage');
  value(main,`M${n}`,null);if(scalar(main,`T${n}`)!=='n.a.'||scalar(main,'T29')!=='n.a.')throw new Error('Missing usage must not be zero');value(main,`M${n}`,input);
}
wb.recalculate();
if(!data.missing_usage)close(scalar(main,'T29'),data.total_estimated_cny,'complete cost');
const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:50},summary:'formula error scan'});
const summary=await wb.inspect({kind:'table',range:'四条件结果!A6:M10',include:'values,formulas',tableMaxRows:5,tableMaxCols:13,maxChars:11000});
await fs.writeFile(path.join(dir,'formula_qa.txt'),`${errors.ndjson}\n${summary.ndjson}`);
for(const [sheetName,range,name] of [['四条件结果','A1:M14','summary.png'],['四条件结果','A15:L27','results.png'],['四条件结果','M15:U29','usage.png'],['四条件结果','A42:M57','supplemental.png'],['离线证据','A6:F9','offline_summary.png'],['离线证据','A14:J18','offline_objects.png'],['离线证据',`A${postHeader-2}:F${postFirst+2}`,'posthoc.png'],['模型对象证据','A7:K15','model_objects.png']]){
  if(process.argv.includes('--posthoc-only')&&name!=='posthoc.png')continue;
  const blob=await wb.render({sheetName,range,scale:1,format:'png'});await fs.writeFile(path.join(dir,name),new Uint8Array(await blob.arrayBuffer()));
}
const target=path.join(out,'count_diagnostic.xlsx');const exported=await SpreadsheetFile.exportXlsx(wb);await exported.save(target);
const re=await SpreadsheetFile.importXlsx(await FileBlob.load(target));const rm=re.worksheets.getItem(main.name);
if(!data.missing_usage)close(scalar(rm,'T29'),data.total_estimated_cny,'reopened total');
for(let i=0;i<rows.length;i++){const r=rows[i],n=i+16;if(r.prediction!=null)close(scalar(rm,`G${n}`),r.prediction,'reopened prediction');else if(scalar(rm,`G${n}`)!=null)throw new Error('Reopened unresolved answer became zero');}
for(const s of [main,audit,model])if(re.worksheets.getItem(s.name).tables.items.length!==1)throw new Error('Missing exported table');
await fs.writeFile(path.join(dir,'qa_summary.json'),JSON.stringify({source:'comparison.json',row_count:rows.length,offline_objects:audRows.length,model_evidence_records:evidenceRows.length,summary:data.summary,total_estimated_cny:data.total_estimated_cny,formula_error_scan:errors.ndjson,price_change_test:testIndex>=0?'passed':'not applicable',blank_zero_usage_test:testIndex>=0?'passed':'not applicable',unresolved_answer_test:'passed',export_reread:'passed',calculation_engine:'artifact-tool',native_excel_engine:'not run'},null,2));
console.log(JSON.stringify({output:target,records:rows.length,offline_objects:audRows.length,model_evidence_records:evidenceRows.length,total_cost:scalar(main,'T29'),formula_error_scan:errors.ndjson}));
