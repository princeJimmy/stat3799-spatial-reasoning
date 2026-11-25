import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {Presentation, PresentationFile} from '@oai/artifact-tool';

const ROOT='/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const BUILD=path.join(ROOT,'work/progress_slides_20261017');
const SKILL='/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.1013.11914/skills/presentations';
const RUNTIME='/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies';
process.env.RUNTIME_NODE_MODULES=path.join(RUNTIME,'node/node_modules');
const {finalizePresentation,applyPresentationChartFont,resolvePresentationFont}=await import(pathToFileURL(path.join(SKILL,'container_tools/artifact_tool_utils.mjs')).href);
const reportPath=path.join(ROOT,'work/gpt4scene_smoke/results/paired10/comparison.json');
const report=JSON.parse(await fs.readFile(reportPath,'utf8'));
const font=resolvePresentationFont({fontFamily:'Arial'});
const P=Presentation.create({slideSize:{width:1280,height:720}});
const C={ink:'#132B3A',accent:'#087F8C',muted:'#526772',light:'#E9F0F3',paper:'#FFFFFF',amber:'#A56520'};
const S=path.join(ROOT,'work/gpt4scene_smoke');
const sourceNotes=(extra='')=>`Sources: ${reportPath}\nExperiment protocol: ${path.join(S,'results/paired10/plan.json')}\nMethod reference: https://arxiv.org/abs/2501.01428\nPublic preprocessed images and annotations: https://huggingface.co/datasets/alexzyqi/GPT4Scene-Val-Annotation\n${extra}`;
const notes=(slide,cn,extra='')=>{slide.speakerNotes.text=`中文讲解\n${cn}\n\n${sourceNotes(extra)}`;};

function text(slide,value,x,y,w,h,size=25,opts={}) {
  const box=slide.shapes.add({geometry:'textbox',name:opts.name||value.slice(0,48),position:{left:x,top:y,width:w,height:h},fill:'none',line:{fill:'none',width:0}});
  box.text=value;
  box.text.style={typeface:font,fontSize:size,color:opts.color||C.ink,bold:opts.bold||false,alignment:opts.align||'left',verticalAlignment:'top',autoFit:'none',insets:0,wrap:'square'};
  return box;
}
function base(title,n,subtitle='') {
  const slide=P.slides.add();slide.background.fill=C.paper;
  text(slide,title,64,42,1152,68,43,{bold:true});
  if(subtitle)text(slide,subtitle,64,112,1152,48,24,{color:C.muted});
  text(slide,'STAT3799  /  Zijie Wang  /  17 Oct 2026',64,679,1000,22,16,{color:C.muted});
  text(slide,String(n).padStart(2,'0'),1155,674,60,28,20,{color:C.muted,align:'right'});
  return slide;
}
function table(slide,values,x,y,w,h,widths,size=24,alignCols=[]) {
  const t=slide.tables.add({rows:values.length,columns:values[0].length,left:x,top:y,width:w,height:h,columnWidths:widths,values});
  t.styleOptions={headerRow:false,bandedRows:false};
  t.borders.assign({style:'solid',fill:'#D4E0E5',width:0.7});
  for(let r=0;r<values.length;r++) {
    t.rows[r].height=h/values.length;
    for(let c=0;c<values[0].length;c++){
      const cell=t.getCell(r,c);
      cell.fill=r===0?C.ink:(r%2===0?'#F1F5F6':C.paper);
      cell.text.style={typeface:font,fontSize:size,bold:r===0,color:r===0?'#FFFFFF':C.ink,verticalAlignment:'middle',alignment:alignCols.includes(c)?'center':'left'};
    }
  }
  return t;
}
async function picture(slide,file,x,y,w,h,alt) {
  const bytes=await fs.readFile(file);
  slide.images.add({blob:bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength),contentType:'image/jpeg',alt,fit:'contain',position:{left:x,top:y,width:w,height:h}});
}

// 1. Minimal cover.
{
  const s=P.slides.add();s.background.fill=C.ink;
  text(s,'GPT4Scene',72,132,1100,80,68,{bold:true,color:'#FFFFFF'});
  text(s,'Progress update',72,229,1100,80,56,{color:'#FFFFFF'});
  text(s,'Pilot results and a plan for checking spatial counts',76,354,1110,90,31,{color:'#BFE3E6'});
  text(s,'Zijie Wang\nSTAT3799\n17 October 2026',76,518,1000,116,25,{color:'#FFFFFF'});
  notes(s,'这次汇报记录从单样例真实推理到十道题配对实验的进展，以及接下来针对空间计数的开发计划。已完成的是基于GPT4Scene数据的方法改编和小规模实验，尚未完成论文完整评测复现。','Status as supplied by the student on 17 October 2026.');
}
// 2. Completed work with an actual sample input.
{
  const s=base('The API inference workflow now runs',2);
  text(s,'Existing GPT4Scene images',64,158,500,42,30,{bold:true});
  text(s,'Marked frames and precomputed BEV maps',64,207,510,74,26);
  text(s,'Qwen3-VL-Plus API',64,305,500,42,30,{bold:true,color:C.accent});
  text(s,'Beijing region. Local image preparation,\nanswer scoring and per-call logs.',64,354,525,91,26);
  text(s,'No local model training or 3D reconstruction',64,489,530,88,28,{bold:true});
  await picture(s,path.join(S,'results/scanqa_scene0011_00_q0/frames.jpg'),624,164,590,321,'Actual 8-frame marked montage for scene0011_00');
  text(s,'First successful question',624,511,590,32,23,{bold:true,color:C.muted});
  text(s,'“What color is the chair in the kitchen?”',624,551,590,66,28);
  text(s,'Model: brown     Reference: brown / dark brown',624,619,590,32,22,{color:C.accent,bold:true});
  notes(s,'API已经恢复访问，样例数据、输入准备、接口适配、真实回答和评分日志均已完成。第一个样例正确回答厨房椅子的颜色。图中是该样例实际使用的标记帧拼图，首次成功推理也使用了BEV。此前用香港身份信息进行支付验证时多次触发风控，学生报告切换回国内北京节点后恢复访问。\n个人电脑只承担下载、图像处理和记录，模型计算由API服务完成。',`Image: ${path.join(S,'results/scanqa_scene0011_00_q0/frames.jpg')}\nFirst result: ${path.join(S,'results/scanqa_scene0011_00_q0/predictions.jsonl')}`);
}
// 3. Actual visual evidence and the paired protocol.
{
  const s=base('Paired pilot: identical frames, with or without BEV',3,'10 ScanQA questions across 3 scenes: 3 color, 3 count, 4 spatial');
  text(s,'A  Marked-frame montage',64,175,750,38,29,{bold:true});
  await picture(s,path.join(S,'results/paired10/scenes/scene0353_00/frames.jpg'),64,224,765,416,'Actual montage for scene0353_00, shared by both conditions');
  text(s,'B  Same montage + BEV',860,175,360,38,29,{bold:true,color:C.accent});
  await picture(s,path.join(S,'results/paired10/scenes/scene0353_00/bev.jpg'),913,220,216,416,'BEV image appended in condition B for scene0353_00');
  text(s,'8 marked frames per scene. One response per condition. Reference answers stay outside the request.',64,640,1150,28,21,{color:C.muted});
  notes(s,'每道题使用同一个模型。A输入一张8帧标记拼图，B在相同拼图后加入BEV及必要说明。这一差异包括BEV图像和对应说明，不能只归因于BEV像素。三个场景为scene0011_00、scene0251_00、scene0353_00，问题为有目的选取，属于探索性样本。每条件只运行一次，Q01_B复用历史结果。设置：max_tokens=256，enable_thinking=false，temperature/top_p/seed未设置，模型别名未锁定版本。未向模型发送参考答案。',`Images: ${path.join(S,'results/paired10/scenes/scene0353_00/frames.jpg')}\n${path.join(S,'results/paired10/scenes/scene0353_00/bev.jpg')}`);
}
// 4. Native editable chart and paired summary.
{
  const s=base('The pilot shows no BEV gain on these 10 questions',4,'Normalized exact match, one response per question and condition');
  const ch=s.charts.add('bar',{
    name:'Pilot exact-match counts',position:{left:64,top:191,width:654,height:370},
    categories:['A: frames','B: frames + BEV'],series:[{name:'Correct answers',values:[4,3],fill:C.ink,points:[{idx:1,fill:C.accent}]}],
    barOptions:{direction:'column',grouping:'clustered',gapWidth:160},hasLegend:false,
    xAxis:{textStyle:{fontSize:24,fill:C.ink},line:{fill:'#ADBCC3',width:1}},
    yAxis:{min:0,max:10,majorUnit:2,numberFormatCode:'0',textStyle:{fontSize:23,fill:C.muted},majorGridlines:{fill:'#DFE7EA',width:1},line:{fill:'none',width:0}},
    dataLabels:{showValue:true,position:'outEnd',numberFormatCode:'0',textStyle:{fontSize:34,bold:true,fill:C.ink}},
    chartFill:'none',plotAreaFill:'none',chartLine:{fill:'none',width:0},plotAreaLine:{fill:'none',width:0}
  });
  applyPresentationChartFont(ch,{fontFamily:font});
  text(s,'Correct answers out of 10',92,158,600,30,22,{color:C.muted});
  text(s,'+55.1%',780,171,400,75,58,{color:C.accent,bold:true});
  text(s,'input tokens after adding BEV',780,249,420,62,27);
  table(s,[['Paired change','Questions'],['Wrong to correct','0'],['Correct to wrong','1'],['Same answer','9']],780,349,433,215,[300,133],23,[1]);
  text(s,'A small, purposive sample with a single run per condition cannot establish BEV’s general effect.',64,598,1150,63,27,{color:C.muted});
  notes(s,'A为4/10，B为3/10。加入BEV后总输入tokens增加约55.1%，0题从错变对、1题从对变错、9题答案相同。此处Same answer是实际最终回答相同，不是仅指正误标签相同。小样本、同场景内相关性、单次运行和未锁定的模型别名限制结论，不能据此推断BEV一般无效。','Chart data: 4 and 3 correct answers out of 10. Token increase calculated from the sums of prompt_tokens in report.rows.');
}
// 5. Concrete counting errors and the score caveat.
{
  const s=base('All three counting questions failed in both conditions',5);
  table(s,[
    ['Question target','Reference','A / B','Difference'],
    ['Brown chairs left of the brown table','4','2 / 2','Under by 2'],
    ['Chairs surrounding the table','2','3 / 3','Over by 1'],
    ['Chairs in the room','3','2 / 2','Under by 1']
  ],64,159,1152,251,[594,142,142,274],25,[1,2]);
  text(s,'Possible causes to inspect',64,443,1100,37,29,{bold:true});
  text(s,'Missing objects, duplicate objects across frames, or an incorrect\nreference object, viewpoint or spatial region.',64,489,1152,79,27);
  text(s,'Scoring caveat',64,590,208,32,25,{bold:true,color:C.accent});
  text(s,'“right” vs “right side” fails exact match. Keep the fixed metric\nand report a separate semantic review.',291,585,920,65,24);
  notes(s,'三道计数题分别为qid70、2719、3424。两组均错，少计两题、多计一题。这里只依据公开参考答案描述数字差异，不能仅凭最终答案断定实际错误机制。模型需要提供对象和证据帧才能进一步检查。\nqid3435两组均答right，而参考是right side/to right of it，所以严格EM为0。离线记录标为语义相同，但该复核由助手事后完成，尚未经学生人工确认。后续保留固定的精确匹配主指标，语义复核单列，不静默改分。',`Qualitative review: ${path.join(S,'results/paired10/reviews.json')}`);
}
// 6. Full cost and audit coverage.
{
  const s=base('The run is inexpensive and leaves a per-call record',6);
  table(s,[
    ['Execution record','Pilot value'],
    ['Successful new API calls','19 / 19'],
    ['Reused historical response','1'],
    ['Total evaluated condition cells','20'],
    ['Estimated cost of new calls','CNY 0.015176'],
    ['Rounded estimate','About CNY 0.0152']
  ],64,158,724,367,[453,271],25,[1]);
  text(s,'Saved for each question',842,168,366,72,30,{bold:true});
  text(s,'Model answer and score\n\nInput / output token usage\n\nRequest latency and status',842,269,366,260,26);
  text(s,'Cost uses the experiment’s nominal rates: CNY 1 / million input tokens and CNY 10 / million output tokens.',64,565,1152,65,23,{color:C.muted});
  text(s,'Actual billing, free quota and discounts remain unchecked.',64,635,1152,30,23,{color:C.amber,bold:true});
  notes(s,'新增调用19次全部成功，另复用1条历史回答，所以两组共20个评测单元。新增调用标价估算为0.015176元，约0.0152元。该估算未核对真实账单，不代表已实际扣费。计价假设为北京地域、输入<=32K、非缓存标价，输入每百万tokens1元、输出10元。A/B成本比较可以计入历史回答原始费用，新增花费则将复用单元设为0。逐题答案、规范化评分、用量和延迟都保留。',`Pricing assumptions are stored in plan.json and comparison.json, checked 17 Oct 2026.\nPricing source recorded in the experiment: https://help.aliyun.com/zh/model-studio/model-pricing\nCall ledger: ${path.join(S,'results/paired10/ledger.json')}`);
}
// 7. Planned comparison and evidence schema. No fabricated object rows.
{
  const s=base('Planned counting workflow',7,'Enumeration and frame-review modules are not implemented yet');
  table(s,[
    ['Condition','What the system does'],
    ['Direct answer','Use the current short-answer baseline'],
    ['Object evidence','List object IDs and evidence frames, then deduplicate and count in Python'],
    ['Targeted frame review','Reopen 1–2 original marked frames when IDs, object decisions or references are unclear']
  ],64,175,1152,285,[283,869],26);
  text(s,'Planned evidence table',64,493,1152,34,28,{bold:true,color:C.accent});
  table(s,[
    ['Object','ID','Evidence frame','Decision','Reason'],
    ['Object label','Object ID','Frame IDs','Include / exclude\nor uncertain','Why it meets\nthe question']
  ],64,545,1152,112,[194,160,248,258,292],23);
  notes(s,'下一步计划先对现有三道计数题保留直接回答基线，再做对象证据枚举，让模型列出对象ID、出现帧和是否符合题意，由Python合并重复ID后计数。遇到编号不清、对象判断冲突或参照物不明确时，自动从本地原始标记帧选择1至2张复核。表格只是计划中的输出字段定义，不是已经生成的模型证据。Object ID表示场景内对象ID。去重前应检查同一个对象ID跨帧是否一致。');
}
// 8. The first engineering gate.
{
  const s=base('First checkpoint: three counting questions',8);
  text(s,'3 questions',64,165,520,80,60,{bold:true,color:C.accent});
  text(s,'Current development and diagnostic set',64,253,545,72,28);
  text(s,'Up to 6 new calls',678,165,537,80,60,{bold:true});
  text(s,'Initial budget for checking the workflow',678,253,537,72,28);
  table(s,[
    ['Step','Expected record'],
    ['Enumerate candidate objects','IDs, evidence frames and inclusion decisions'],
    ['Compute the count in Python','Deduplicated included IDs and final count'],
    ['Check ambiguous evidence','Selected original frames and revised decisions']
  ],64,340,1152,246,[380,772],26);
  text(s,'Original marked frames are available. This checkpoint tests the implementation and helps locate errors.',64,632,1152,32,23,{color:C.muted});
  notes(s,'第一阶段只用现有三道计数题开发，最多增加六次API调用，目标是检查流程和定位错误，不用于提出泛化性能结论。相关原始图片已确认可用。当前枚举和复核模块尚未实现。交付物是对象证据表、Python去重计数记录和必要时的复核记录。');
}
// 9. Future evaluation with the additional reread control.
{
  const s=base('Evaluation on new scenes',9);
  text(s,'Can explicit object evidence and a small review budget improve\nspatial counting without training the model?',64,154,1152,95,32,{bold:true,color:C.accent});
  table(s,[
    ['Comparison','Purpose'],
    ['Direct answer','Measure the current baseline'],
    ['Object enumeration + Python count','Test explicit object evidence and deduplication'],
    ['Enumeration + reread the same montage','Control for an additional model check'],
    ['Enumeration + selected original frames','Test whether clearer targeted evidence helps']
  ],64,263,1152,292,[577,575],25);
  text(s,'Develop on the current cases, then freeze rules and evaluate on different scenes.\nReport accuracy, paired corrections and uncertainty, latency, and the cost of every call.',64,605,1152,65,24,{color:C.muted});
  notes(s,'这页均为后续计划。当前题目作为开发诊断集，规则在开发集上确定后，到不同场景测试。额外加入只重新看一次原拼图的对照，区分再次检查本身与清晰原始帧带来的作用。评估准确率、纠错和引入的新错误、配对差异及不确定性，完整记录所有调用的tokens、延迟和费用。已有20个回答不能验证枚举或视觉复核方案有效。核心研究问题是不训练模型，显式整理对象证据并有限复核，能否低成本改善空间计数并提高答案可检查性。');
}
// 10. Exact per-question output appendix.
{
  const s=base('Appendix: question-level pilot results',10,'A = marked-frame montage. B = the same montage plus BEV.');
  const labels=['Chair color','Brown chairs left of table','Object by table under TV','Cabinet color','Chairs surrounding table','Object left of half-round table','Bed-sheet color','Chairs in the room','Object above calendar','Printer relative to bed'];
  const refs=['brown / dark brown','4','trash can','white','2','trash can','blue','3','shelf','right side'];
  const vals=[['Q','Target','Reference','A','B','EM A/B']];
  for(const [i,r]of report.rows.entries())vals.push([`Q${String(i+1).padStart(2,'0')}`,labels[i],refs[i],r.A.pred,r.B.pred,`${r.A.normalized_em}/${r.B.normalized_em}`]);
  table(s,vals,64,169,1152,449,[92,388,232,154,154,132],22,[0,3,4,5]);
  notes(s,'本页保留十道题的最终回答与精确匹配得分，便于追踪后续修改。Q01–03: scene0011_00，Q04–06: scene0251_00，Q07–10: scene0353_00。Q01_B复用首条成功回答。目标列为简短标签，部分参考答案采用简写，完整题目和参考答案如下。\n'+report.rows.map((r,i)=>`Q${i+1}, qid ${r.qid}, ${r.scene_id}: ${r.question}\nReference: ${r.references.join(' / ')}\nA: ${r.A.pred}; B: ${r.B.pred}`).join('\n\n'));
}

await fs.mkdir(path.join(BUILD,'previews'),{recursive:true});
for(const [i,slide]of P.slides.items.entries()){
  const stem=`slide-${String(i+1).padStart(2,'0')}`;
  const png=await P.export({slide,format:'png',scale:1});
  await fs.writeFile(path.join(BUILD,'previews',stem+'.png'),new Uint8Array(await png.arrayBuffer()));
  const layout=await slide.export({format:'layout'});
  await fs.writeFile(path.join(BUILD,'previews',stem+'.layout.json'),await layout.text());
}
const candidatePath=path.join(BUILD,'draft.pptx');
await(await PresentationFile.exportPptx(P)).save(candidatePath);
await fs.writeFile(path.join(BUILD,'presentation.json'),JSON.stringify(P.toProto()));
const requirements={requiredNativeTableOwnerSlides:[4,5,6,7,8,9,10],requiredNativeChartOwnerSlides:[4],materializeLiteralChartWorkbooks:true};
const finalPath=path.join(ROOT,'outputs/STAT3799_Progress_Update_2026-10-17_Reviewed.pptx');
const result=await finalizePresentation({
  ...requirements,workspaceDir:ROOT,candidatePath,finalPath,
  pythonExecutable:path.join(RUNTIME,'python/bin/python3'),
  integrityValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_layout_geometry.py'),
  layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry','--validate-heading-fit',...requirements.requiredNativeTableOwnerSlides.flatMap(n=>['--require-native-table-slide',String(n)])],
  fontPolicy:{basis:'design',families:[font]},verifyArtifactToolImport:true,
  receiptPath:path.join(BUILD,'validation.json')
});
console.log(JSON.stringify({finalPath,slides:P.slides.items.length,result}));
