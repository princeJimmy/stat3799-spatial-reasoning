import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Workbook, SpreadsheetFile, FileBlob} from '@oai/artifact-tool';

const dir = path.dirname(fileURLToPath(import.meta.url));
const outputDir = path.dirname(dir);
const sourcePath = path.join(outputDir, 'comparison.json');
const data = JSON.parse(await fs.readFile(sourcePath, 'utf8'));
const expectedIds = [0,70,64,2713,2719,2741,3417,3424,3425,3435];
if (data.rows.length !== 10 || data.calls.length !== 20) throw new Error('Expected 10 paired questions and 20 condition records');
if (JSON.stringify(data.rows.map(x=>x.qid)) !== JSON.stringify(expectedIds)) throw new Error('Frozen question IDs differ');
if (new Set(data.calls.map(x=>x.cell_id)).size !== 20) throw new Error('Duplicate call IDs');

const wb = Workbook.create();
const main = wb.worksheets.add('配对比较');
const source = wb.worksheets.add('调用记录');
const ink = '#172B4D', blue = '#244A73', muted = '#52657A';
const fmtInt = '#,##0;[Red]-#,##0;0';
const fmtCost = '0.000000;[Red]-0.000000;0.000000';
const fmtDelta = '+#,##0;[Red]-#,##0;0';
const fmtCostDelta = '+0.000000;[Red]-0.000000;0.000000';
const q = name => `'${name.replaceAll("'", "''")}'`;
const col = n => { let s=''; for(n++;n;n=Math.floor((n-1)/26)) s=String.fromCharCode(65+(n-1)%26)+s; return s; };
const cell = (sheet,address,value) => { sheet.getRange(address).values=[[value??null]]; };
const formula = (sheet,address,value) => { sheet.getRange(address).formulas=[[value]]; };
const sum = values => values.reduce((a,b)=>a+b,0);
const text = value => value == null ? '' : String(value);
const category = value => ({color:'颜色',count:'计数',spatial:'空间关系'}[value]??text(value));
const reviewText = value => {
  if (!value) return '';
  if (typeof value === 'string') return value;
  return [value.classification,value.observation,`离线语义：A=${value.semantic_A}；B=${value.semantic_B}。未人工确认。`].filter(Boolean).join('\n');
};
const failText = call => text(call.failure_note ?? call.error ?? call.failure ?? (call.status==='ok'?'':call.status));
const body = (sheet,range) => {
  sheet.showGridLines=false;
  sheet.getRange(range).format={font:{name:'Arial',size:10,color:ink},verticalAlignment:'center'};
};
const header = (sheet,range) => {
  sheet.getRange(range).format={fill:blue,font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},wrapText:true,horizontalAlignment:'center',verticalAlignment:'center',rowHeight:42,borders:{insideVertical:{style:'thin',color:'#FFFFFF'}}};
};
const title = (sheet,address,value) => {
  cell(sheet,address,value);
  sheet.getRange(address).format.font={name:'Arial',size:15,bold:true,color:ink};
};
const widths = (sheet,arr,lastRow) => arr.forEach((v,i)=>{sheet.getRange(`${col(i)}1:${col(i)}${lastRow}`).format.columnWidthPx=v;});
const rowBand = (sheet,first,last,lastCol) => { for(let r=first;r<=last;r++) if((r-first)%2) sheet.getRange(`A${r}:${lastCol}${r}`).format.fill='#F2F6FA'; };
const total = (sheet,range) => { sheet.getRange(range).format={fill:'#E6EDF5',font:{name:'Arial',size:10,bold:true,color:ink},borders:{top:{style:'thin',color:blue}}}; };

// Source measurements remain one record per condition. Cost is calculated beside usage.
body(source,'A1:Y32');
source.tabColor='#8EA6BD';
widths(source,[100,60,110,75,140,85,78,110,110,110,110,110,110,100,120,120,240,100,440,300,90,300,500,110,110],32);
source.getRange('A1:Y32').format.rowHeight=25;
title(source,'A2','20 次条件记录与名义费用');
cell(source,'A4','输入价 CNY/百万'); cell(source,'B4',data.pricing.input_per_million);
cell(source,'C4','输出价 CNY/百万'); cell(source,'D4',data.pricing.output_per_million);
cell(source,'E4','价格核对日期'); cell(source,'F4',data.pricing.checked_date);
cell(source,'G4','模型'); cell(source,'H4',data.model);
source.getRange('A4:D4').format.wrapText=true;
source.getRange('A4:W4').format.rowHeight=34;
for(const address of ['B4','D4']) source.getRange(address).format={fill:'#FFF2CC',numberFormat:'0.00',horizontalAlignment:'right'};
cell(source,'A5',`价格来源：${data.pricing.source}。北京地域，输入 ≤32K，按未缓存标价估算。`);
cell(source,'A6','图像 tokens 已包含在输入 tokens 内，不重复计价。名义费用不等于实际账单，免费额度、折扣与供应商缓存计费未核实。');
cell(source,'A7','记录来源：comparison.json；历史复用保留原始调用耗时，本轮新增费用为 0。原始 usage 保留在右侧。');
source.getRange('A5:A7').format.font={name:'Arial',size:10,color:muted,italic:true};
const sourceHeaders=['调用ID','题号','条件','问题ID','场景','状态','历史复用','输入 tokens','输出 tokens','总 tokens','图像 tokens','文本 tokens','缓存 tokens','原始耗时（秒）','名义费用（CNY）','本轮新增（CNY）','模型原始回答','严格 EM','请求缓存键','Request ID','本轮尝试','失败说明','原始 usage JSON','离线语义（0/1）','人工确认'];
source.getRange('A8:Y8').values=[sourceHeaders];
const calls=[...data.calls].sort((a,b)=>a.number-b.number || a.arm.localeCompare(b.arm));
source.getRange('A9:Y28').values=calls.map(c=>[
  c.cell_id,c.number,c.arm==='A'?'A：仅帧图':'B：帧图+BEV',c.qid,c.scene_id,c.status,c.reused?'是':'否',
  c.prompt_tokens??null,c.completion_tokens??null,c.total_tokens??null,c.image_tokens??null,c.text_tokens??null,c.cached_tokens??null,c.elapsed_seconds??null,
  null,null,c.pred??null,c.normalized_em??null,c.cache_key??null,c.request_id??c.requestid??null,c.new_api_attempt?'是':'否',failText(c),JSON.stringify(c.usage??null),data.rows.find(r=>r.number===c.number).review?.[`semantic_${c.arm}`]??null,data.rows.find(r=>r.number===c.number).review?.human_confirmed?'是':'否'
]);
formula(source,'O9','=IF(AND(ISNUMBER(H9),ISNUMBER(I9)),(H9*$B$4+I9*$D$4)/1000000,"n.a.")'); source.getRange('O9:O28').fillDown();
formula(source,'P9','=IF(G9="是",0,O9)'); source.getRange('P9:P28').fillDown();
source.tables.add('A8:Y28',true,'CallRecords');
source.getRange('A9:Y28').format.fill='#FFFFFF';
rowBand(source,9,28,'Y'); header(source,'A8:Y8');
source.getRange('A9:Y28').format.verticalAlignment='top';
source.getRange('H9:M30').setNumberFormat(fmtInt);
source.getRange('N9:N30').setNumberFormat('0.000');
source.getRange('O9:P30').setNumberFormat(fmtCost);
source.getRange('Q9:Q28').format.wrapText=true;
source.getRange('S9:T28').format.wrapText=true;
source.getRange('V9:W28').format.wrapText=true;
source.getRange('A9:Y28').format.rowHeight=48;
source.getRange('R9:R28').setNumberFormat('0');
source.getRange('G9:G28').format.horizontalAlignment='center';
source.getRange('R9:R28').format.horizontalAlignment='center';
source.getRange('H9:P30').format.horizontalAlignment='right';
cell(source,'A30','合计');
for(const c of ['H','I','J','K','L','M','N','O','P']) formula(source,`${c}30`,`=IF(COUNT(${c}9:${c}28)=ROWS(${c}9:${c}28),SUM(${c}9:${c}28),"n.a.")`);
total(source,'A30:Y30');
cell(source,'A32','离线语义列来自 reviews.json 的事后复核；严格 EM 为程序判分，0=未匹配，1=匹配。语义复核未经用户人工确认。');
source.getRange('A32').format.font={name:'Arial',size:10,color:muted,italic:true};
source.getRange('F9:F28').conditionalFormats.add('cellIs',{operator:'notEqual',formula:'"ok"',format:{fill:'#FCE4D6',font:{color:'#9C3D10',bold:true}}});
source.freezePanes.freezeRows(8); source.freezePanes.freezeColumns(3);

body(main,'A1:T24'); main.tabColor=blue;
widths(main,[56,75,140,100,340,260,220,90,220,90,105,110,110,110,110,125,125,125,480,340],24);
main.getRange('A1:T24').format.rowHeight=25;
title(main,'A2','GPT4Scene：10 题配对试验');
main.getRange('A2:T2').format.borders={bottom:{style:'thin',color:blue}};
cell(main,'A3','A：8 帧标记图拼图。B：相同拼图加 BEV。正式指标为严格 normalized EM，语义解释独立记录。');
main.getRange('A3').format.font={name:'Arial',size:10,color:muted,italic:true};
formula(main,'E4','= "A 严格EM："&COUNTIFS(H8:H17,1)&" / "&ROWS(H8:H17)&"（"&TEXT(COUNTIFS(H8:H17,1)/ROWS(H8:H17),"0%")&"）"');
formula(main,'G4','= "B 严格EM："&COUNTIFS(J8:J17,1)&" / "&ROWS(J8:J17)&"（"&TEXT(COUNTIFS(J8:J17,1)/ROWS(J8:J17),"0%")&"）"');
formula(main,'I4','= "改善 "&COUNTIFS(K8:K17,"改善")&" 题；变差 "&COUNTIFS(K8:K17,"变差")&" 题"');
formula(main,'K4','= "同对 "&COUNTIFS(K8:K17,"同对")&"；同错 "&COUNTIFS(K8:K17,"同错")');
formula(main,'E5',`="离线语义复核（未人工确认）：A "&COUNTIFS(${q(source.name)}!$C$9:$C$28,"A：仅帧图",${q(source.name)}!$X$9:$X$28,1)&" / 10；B "&COUNTIFS(${q(source.name)}!$C$9:$C$28,"B：帧图+BEV",${q(source.name)}!$X$9:$X$28,1)&" / 10。"`);
cell(main,'I5','Q01 的 B 条件为历史试点复用；未参与本轮新增调用。');
cell(main,'E6',`模型：${data.model}；评分：${data.scoring_version}。`);
cell(main,'I6','所有差值 = B − A；名义费用包含历史推理，实际扣费与免费额度未知。');
main.getRange('E5:E6').format.font={name:'Arial',size:10,color:muted,italic:true};
main.getRange('I5:I6').format.font={name:'Arial',size:10,color:muted,italic:true};
main.getRange('E4:K4').format.font={name:'Arial',size:10,bold:true,color:ink};
const mainHeaders=['题号','问题ID','场景','类型','问题','参考答案（全部）','A 回答','A 严格EM','B 回答','B 严格EM','BEV 效应','Δ输入 tokens','Δ输出 tokens','Δ总 tokens','Δ图像 tokens','Δ名义费用（CNY）','A 名义费用（CNY）','B 名义费用（CNY）','语义复核（未人工确认）','失败与复用说明'];
main.getRange('A7:T7').values=[mainHeaders];
main.getRange('A8:T17').values=data.rows.map(r=>[r.number,r.qid,r.scene_id,category(r.category),r.question,r.references.join('\n'),null,null,null,null,null,null,null,null,null,null,null,null,reviewText(r.review),[
  failText(r.A)?`A：${failText(r.A)}`:'',failText(r.B)?`B：${failText(r.B)}`:'',r.A.reused?'A：复用历史结果':'',r.B.reused?'B：复用历史试点结果':''].filter(Boolean).join('\n')]);
const src=(column,row,arm)=>`INDEX(${q(source.name)}!$${column}$9:$${column}$28,MATCH("Q"&TEXT($A${row},"00")&"_${arm}",${q(source.name)}!$A$9:$A$28,0))`;
for(let row=8;row<=17;row++) {
  for(const [arm,answer,score,cost] of [['A','G','H','Q'],['B','I','J','R']]) {
    formula(main,`${answer}${row}`,`=IF(${src('Q',row,arm)}="","",${src('Q',row,arm)})`);
    formula(main,`${score}${row}`,`=IF(${src('F',row,arm)}="ok",${src('R',row,arm)},"未完成")`);
    formula(main,`${cost}${row}`,`=${src('O',row,arm)}`);
  }
  formula(main,`K${row}`,`=IF(AND(ISNUMBER(H${row}),ISNUMBER(J${row})),IF(J${row}>H${row},"改善",IF(J${row}<H${row},"变差",IF(H${row}=1,"同对","同错"))),"未完成")`);
  for(const [dest,from] of [['L','H'],['M','I'],['N','J'],['O','K']]) formula(main,`${dest}${row}`,`=IF(AND(ISNUMBER(${src(from,row,'A')}),ISNUMBER(${src(from,row,'B')})),${src(from,row,'B')}-${src(from,row,'A')},"n.a.")`);
  formula(main,`P${row}`,`=IF(AND(ISNUMBER(Q${row}),ISNUMBER(R${row})),R${row}-Q${row},"n.a.")`);
}
main.tables.add('A7:T17',true,'PairedResults'); main.getRange('A8:T17').format.fill='#FFFFFF'; rowBand(main,8,17,'T'); header(main,'A7:T7');
main.getRange('A8:T17').format.verticalAlignment='top';
main.getRange('E8:K17').format.wrapText=true; main.getRange('S8:T17').format.wrapText=true;
main.getRange('A8:T17').format.rowHeight=70;
main.getRange('A8:D17').format.horizontalAlignment='center';
main.getRange('H8:H17').format.horizontalAlignment='center'; main.getRange('J8:K17').format.horizontalAlignment='center';
main.getRange('L8:O18').setNumberFormat(fmtDelta);
main.getRange('P8:P18').setNumberFormat(fmtCostDelta);
main.getRange('Q8:R18').setNumberFormat(fmtCost);
main.getRange('L8:R18').format.horizontalAlignment='right';
for(const range of ['H8:H17','J8:J17']) main.getRange(range).conditionalFormats.add('cellIs',{operator:'equal',formula:0,format:{fill:'#FCE4D6',font:{color:'#9C3D10'}}});
main.getRange('K8:K17').conditionalFormats.add('cellIs',{operator:'equal',formula:'"改善"',format:{fill:'#E2F0D9',font:{color:'#375623',bold:true}}});
main.getRange('K8:K17').conditionalFormats.add('cellIs',{operator:'equal',formula:'"变差"',format:{fill:'#FCE4D6',font:{color:'#9C3D10',bold:true}}});
cell(main,'A18','合计');
for(const c of ['L','M','N','O','P','Q','R']) formula(main,`${c}18`,`=IF(COUNT(${c}8:${c}17)=ROWS(${c}8:${c}17),SUM(${c}8:${c}17),"n.a.")`);
total(main,'A18:T18');
cell(main,'E20','同错表示 A、B 均未严格匹配任一参考答案，不自动等同于语义错误。');
cell(main,'E21','每个条件仅一个样本输出。此小样本不支持总体性能、显著性或因果结论。');
cell(main,'E22','3 个场景；颜色 3 题、计数 3 题、空间 4 题。目的抽样，仅作探索。');
formula(main,'E23',`="本轮新增 19 次的名义费用："&TEXT(${q(source.name)}!P30,"0.000000")&" 元；20 个 A/B 条件的完整名义费用："&TEXT(SUM(Q18:R18),"0.000000")&" 元。"`);
cell(main,'E24','语义复核仅补充 Q10 的同义表达 right；参考为 right side / to right of it，严格 EM 不计为正确。');
main.getRange('E20:E24').format.font={name:'Arial',size:10,color:muted,italic:true};
main.freezePanes.freezeRows(7); main.freezePanes.freezeColumns(2);

// Independent numerical checks and a reversible input-change check.
const close=(actual,expected,label)=>{ if(typeof actual!=='number'||Math.abs(actual-expected)>1e-10) throw new Error(`${label}: ${actual} != ${expected}`); };
const scalar=(sheet,address)=>sheet.getRange(address).values[0][0];
const calcCost=c=>(c.prompt_tokens*data.pricing.input_per_million+c.completion_tokens*data.pricing.output_per_million)/1e6;
for(let i=0;i<calls.length;i++) if(calls[i].prompt_tokens!=null&&calls[i].completion_tokens!=null) close(scalar(source,`O${i+9}`),calcCost(calls[i]),calls[i].cell_id);
for(let i=0;i<data.rows.length;i++) {
  const r=data.rows[i], row=i+8;
  if(r.A.status==='ok'&&r.B.status==='ok') {
    close(scalar(main,`H${row}`),r.A.normalized_em,`A EM ${r.qid}`);
    close(scalar(main,`J${row}`),r.B.normalized_em,`B EM ${r.qid}`);
    close(scalar(main,`P${row}`),calcCost(r.B)-calcCost(r.A),`delta cost ${r.qid}`);
  }
}
const originalInput=scalar(source,'H9'); const originalRate=scalar(source,'B4');
const originalMain=scalar(main,'Q8');
cell(source,'B4',originalRate*2); close(scalar(main,'Q8'),originalMain+originalInput*originalRate/1e6,'rate change propagation');
cell(source,'B4',originalRate);
cell(source,'H9',0); close(scalar(source,'O9'),scalar(source,'I9')*scalar(source,'D4')/1e6,'zero input retained');
cell(source,'H9',null); if(scalar(source,'O9')!=='n.a.'||scalar(main,'P8')!=='n.a.') throw new Error('Missing input must stay unavailable');
cell(source,'H9',originalInput);

wb.recalculate();
close(scalar(main,'Q18'),data.summary.A.nominal_cny,'A total'); close(scalar(main,'R18'),data.summary.B.nominal_cny,'B total');
close(scalar(source,'P30'),data.summary.new_nominal_cny,'new nominal total');
const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:50},summary:'final formula error scan'});
const overview=await wb.inspect({kind:'table',range:'配对比较!K7:R18',include:'values,formulas',tableMaxRows:12,tableMaxCols:8,maxChars:9000});
await fs.writeFile(path.join(dir,'formula_qa.txt'),`${errors.ndjson}\n${overview.ndjson}`);
for(const [sheetName,range,name] of [['调用记录','A1:P16','calls_usage.png']]) {
  const blob=await wb.render({sheetName,range,scale:1,format:'png'});
  await fs.writeFile(path.join(dir,name),new Uint8Array(await blob.arrayBuffer()));
}
const xlsx=await SpreadsheetFile.exportXlsx(wb); await xlsx.save(path.join(outputDir,'paired_comparison.xlsx'));
const roundtrip=await SpreadsheetFile.importXlsx(await FileBlob.load(path.join(outputDir,'paired_comparison.xlsx')));
const readMain=roundtrip.worksheets.getItem('配对比较'); const readSource=roundtrip.worksheets.getItem('调用记录');
close(scalar(readMain,'Q18'),data.summary.A.nominal_cny,'exported A total'); close(scalar(readMain,'R18'),data.summary.B.nominal_cny,'exported B total'); close(scalar(readSource,'P30'),data.summary.new_nominal_cny,'exported new cost');
if(readMain.tables.items.length!==1||readSource.tables.items.length!==1) throw new Error('Exported tables are missing');
close(scalar(readSource,'N10'),1.101,'historical raw latency retained');
close(scalar(readMain,'H17'),0,'Q10 A strict EM'); close(scalar(readMain,'J17'),0,'Q10 B strict EM');
close(scalar(readSource,'X27'),1,'Q10 A semantic review'); close(scalar(readSource,'X28'),1,'Q10 B semantic review');
if(calls.some(c=>c.status!=='ok')) throw new Error('Unexpected failed call');
await fs.writeFile(path.join(dir,'qa_summary.json'),JSON.stringify({source:sourcePath,rows:data.rows.length,calls:calls.length,summary:data.summary,inputChangeTest:'passed',missingVsZeroTest:'passed',exportReread:'passed',recalculationEngine:'artifact-tool',excelNativeEngine:'not run',errorScan:errors.ndjson},null,2));
console.log(JSON.stringify({output:path.join(outputDir,'paired_comparison.xlsx'),summary:data.summary,previews:dir,errorScan:errors.ndjson},null,2));
