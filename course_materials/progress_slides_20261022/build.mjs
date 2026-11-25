import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {pathToFileURL} from 'node:url';
import {FileBlob, PresentationFile} from '@oai/artifact-tool';

const ROOT='/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计';
const BUILD=path.join(ROOT,'work/progress_slides_20261022');
const SOURCE=path.join(ROOT,'outputs/STAT3799_Progress_Update_2026-10-17_Final.pptx');
const SKILL='/Users/wtf/.codex/plugins/cache/openai-primary-runtime/presentations/26.1020.11348/skills/presentations';
const RUNTIME='/Users/wtf/.cache/codex-runtimes/codex-primary-runtime/dependencies';
process.env.RUNTIME_NODE_MODULES=path.join(RUNTIME,'node/node_modules');
const {finalizePresentation}=await import(pathToFileURL(path.join(SKILL,'container_tools/artifact_tool_utils.mjs')).href);
const DATA=path.join(ROOT,'work/gpt4scene_smoke');
const FILES={
 diagnostic:path.join(DATA,'results/count_diagnostic12/comparison.json'),
 verification:path.join(DATA,'results/object_verify15/analysis.json'),
 findings:path.join(DATA,'results/object_verify15/FINDINGS.txt'),
 revision:path.join(DATA,'results/protocol_revision_v2/revision_status.json'),
 protocol:path.join(DATA,'results/protocol_revision_v2/PROTOCOL.txt'),
 metadata:path.join(DATA,'results/protocol_revision_v2/metadata_findings.txt'),
 feedback:path.join(DATA,'results/protocol_revision_v2/human_review/submissions/20261020_004732/feedback.txt'),
 manifest:path.join(DATA,'results/protocol_revision_v2/human_review/manifest.json'),
};
const diag=JSON.parse(await fs.readFile(FILES.diagnostic,'utf8'));
const verify=JSON.parse(await fs.readFile(FILES.verification,'utf8'));
const revision=JSON.parse(await fs.readFile(FILES.revision,'utf8'));
const sourceBytes=await fs.readFile(SOURCE);
const sourceHash=crypto.createHash('sha256').update(sourceBytes).digest('hex');
const backup=path.join(BUILD,'source_20261017_backup.pptx');
try {await fs.access(backup);} catch {await fs.writeFile(backup,sourceBytes);}
const P=await PresentationFile.importPptx(await FileBlob.load(SOURCE));
const inspected=JSON.parse(await fs.readFile(path.join(BUILD,'source-inspection.json'),'utf8'));
P.slides.keep([0,1,2,3,4,5,9]);
const slideAnchor=s=>s.id.startsWith('sl/')?s.id:'sl/'+s.id;
const initialSlides=P.slides.items.map(slideAnchor);
const appendixId=initialSlides[6];

for(const r of inspected.filter(r=>r.index<=5||r.index===9)) {
 for(const e of r.elements){
  if(e.kind==='textbox'&&e.text?.includes('STAT3799  /  Zijie Wang  /  17 Oct 2026')) P.resolve(e.id).text.replace('17 Oct 2026','22 Oct 2026');
 }
}
P.resolve('sh/k3yl0zql').text='Counting diagnostics and object evidence verification';
P.resolve('sh/7qp4be9c').text.replace('17 October 2026','22 October 2026');
P.resolve('sh/pc76hkr2').text='Paired pilot: cost and saved records';
P.resolve(inspected[4].elements.find(e=>e.text==='All three counting questions failed in both conditions').id).text='Paired pilot: all three counting questions failed';
P.resolve('tb/nypc3i5c').cells.set(10,1,'Wardrobe relative to bed');
P.resolve('sh/zelojyl8').text='15';
P.resolve(initialSlides[0]).speakerNotes.text='中文讲解\n本次更新保留10月17日的配对实验记录，并补入随后两轮真实诊断实验、对象证据协议修订、作者元数据核查和人工复核进度。截止2026年10月22日，近期新增27次模型调用。对象核验模块尚未通过完整验收，人工复核只有第一帧的部分草稿，尚未完成。\n\nSources:\n'+Object.values(FILES).join('\n');

const C={ink:'#132B3A',accent:'#087F8C',muted:'#526772',paper:'#FFFFFF',amber:'#A56520'};
const FONT='Arial';
function text(slide,value,x,y,w,h,size=25,opts={}){
 const b=slide.shapes.add({geometry:'textbox',name:opts.name||value.slice(0,48),position:{left:x,top:y,width:w,height:h},fill:'none',line:{fill:'none',width:0}});
 b.text=value;
 b.text.style={typeface:FONT,fontSize:size,color:opts.color||C.ink,bold:!!opts.bold,alignment:opts.align||'left',verticalAlignment:'top',autoFit:'none',insets:0,wrap:'square'};
 return b;
}
function base(title,n,subtitle=''){
 const s=P.slides.add();s.background.fill=C.paper;
 text(s,title,64,42,1152,68,43,{bold:true});
 if(subtitle)text(s,subtitle,64,112,1152,48,24,{color:C.muted});
 text(s,'STAT3799  /  Zijie Wang  /  22 Oct 2026',64,679,1000,22,16,{color:C.muted});
 text(s,String(n).padStart(2,'0'),1155,674,60,28,20,{color:C.muted,align:'right'});
 return s;
}
function table(s,values,x,y,w,h,widths,size=24,alignCols=[]){
 const t=s.tables.add({rows:values.length,columns:values[0].length,left:x,top:y,width:w,height:h,columnWidths:widths,values});
 t.styleOptions={headerRow:false,bandedRows:false};
 t.borders.assign({style:'solid',fill:'#D4E0E5',width:0.7});
 for(let r=0;r<values.length;r++){
  t.rows[r].height=h/values.length;
  for(let c=0;c<values[0].length;c++){
   const cell=t.getCell(r,c);cell.fill=r===0?C.ink:(r%2===0?'#F1F5F6':C.paper);
   cell.text.style={typeface:FONT,fontSize:size,bold:r===0,color:r===0?'#FFFFFF':C.ink,verticalAlignment:'middle',alignment:alignCols.includes(c)?'center':'left'};
  }
 }
 return t;
}
function notes(s,cn,sources){s.speakerNotes.text=`中文讲解\n${cn}\n\nSources:\n${sources.join('\n')}\nStatus reviewed for the 22 October 2026 update. Local run records are the source of experimental numbers.`;}
function money(n){return Number(n).toFixed(6);}

// 7. Completed two-factor counting diagnostic.
{
 const s=base('Counting diagnostic: resolution and evidence',7,'3 development questions, 12 fresh calls, the same 8 frames in every condition');
 const c=diag.summary;
 table(s,[
  ['Cell size','Response','Outcome across 3 questions','Cost (CNY)'],
  ['256 px','Direct','3 UNKNOWN',money(c.C1.estimated_cny)],
  ['256 px','Evidence + merge','3 unresolved after format normalization',money(c.C2.estimated_cny)],
  ['512 px','Direct','Table-side answer 2 correct, 2 UNKNOWN',money(c.C3.estimated_cny)],
  ['512 px','Evidence + merge','3 unresolved after format normalization',money(c.C4.estimated_cny)],
 ],64,174,1152,355,[140,235,555,222],24,[0,3]);
 text(s,'All 12 calls completed. Total estimated cost: CNY '+money(diag.total_estimated_cny),64,549,1152,38,26,{bold:true,color:C.accent});
 text(s,'Evidence replies used a Frame prefix. Original failures and the supplemental parsing remain separate.',64,596,1152,58,23,{color:C.muted});
 notes(s,'本轮允许UNKNOWN，与上一轮强制短答的口径不同，不能直接比较准确率。四条件使用同8帧与相同排列，从原图分别生成256和512单格拼图。max_tokens=4096，temperature=0，enable_thinking=false，每格一次新调用。高清直接回答仅桌边题给出2且匹配参考。六个枚举回答均使用Frame前缀，严格解析失败；补充解析只去掉冻结帧标签的固定前缀，没有改对象判断或追加请求。补充解析后六项仍覆盖不完整。Direct仅需返回整数即可评分，而Evidence还经过覆盖与未决门槛。结果暴露对象绑定和参照问题，尚未证明枚举有效。费用按冻结的输入1元/百万、输出10元/百万估算，实际账单未知。',[FILES.diagnostic,path.join(DATA,'results/count_diagnostic12/protocol_deviation.json')]);
}
// 8. Completed object checks, with unresolved and invalid outcomes visible.
{
 const s=base('Object verification is still unreliable',8,'12 specified-ID checks and 3 independent scans of full original frames');
 table(s,[
  ['Check','Observed result'],
  ['Clear-chair controls','3/4 retained. ID 59 remains unresolved.'],
  ['Two historical wrong frames','1/2 passed rejection. The other reply failed evidence fields.'],
  ['Uncertain ID association','ID 26 received a confident chair binding without clear support.'],
  ['Independent frame scans','0/3 meet field rules. Omission recovery remains unmeasured.'],
 ],64,174,1152,327,[360,792],25);
 text(s,'15/15 API responses completed. Estimated cost: CNY '+money(verify.summary.total_estimated_cny_uncached),64,531,1152,40,27,{bold:true,color:C.accent});
 text(s,'Two fresh-context assistant reviews provide provisional references. Human confirmation is pending.',64,596,1152,62,24,{color:C.amber});
 notes(s,'使用完整原图，隐藏旧分类、解释和参考数量。清楚椅子2、3、4保留，59未决。四条正式保留里包含V06：卧室2081帧ID26，不能将保留4解释为4个正确对象。两份助手审查均将这个映射留为未决，尚无人工真值，所以报告不受支持的确定升级风险。历史错帧中一条正确表示不存在且字段有效，另一条也回答不存在但下游证据为空，仍按冻结规则无效。三次扫描的JSON均可解析，但绑定不明时仍输出确定object_id等字段组合违规。未决不当作正确纠错，0个有效扫描不等于没有遗漏。本轮未产生场景总数。',[FILES.verification,FILES.findings,path.join(DATA,'object_verify.py')]);
}
// 9. Unaltered source evidence for the current object-binding bottleneck.
{
 const s=base('ID 26 exposes an object-association risk',9);
 const file=path.join(DATA,'data/images_2D/val/2D_image_mark_val_64imgs/scene0353_00/2081.jpg');
 const b=await fs.readFile(file);
 s.images.add({blob:b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength),contentType:'image/jpeg',alt:'Unmodified full original frame 2081 with projected labels 2 and 26',fit:'contain',position:{left:64,top:146,width:680,height:508}});
 text(s,'Same frame, two labels',786,162,430,64,29,{bold:true,color:C.accent});
 text(s,'ID 2 sits within a clearly visible chair. ID 26 lies near the desk edge.',786,241,430,112,26);
 text(s,'The verifier links 26 to that nearby chair, citing proximity as its main support.',786,382,430,125,26);
 text(s,'Both assistant references leave this association unresolved.',786,544,430,96,25,{color:C.amber,bold:true});
 text(s,'scene0353_00, frame 2081, full original marked image',64,651,680,23,18,{color:C.muted});
 notes(s,'图为未经新增标注或裁剪的完整原图。数字2处于蓝色坐垫区域，数字26在桌边附近。模型V06自行写明26位于桌面附近，却因邻近ID2座面/靠背而确认它是椅子，且通过全部字段规则。这说明合法JSON、自洽解释和再次调用本身不能独立保证对应关系。原图中的数字是投影标记，其落点不自动代表所属物体的可见表面。两份盲审对此映射保持未决，尚未获得人工真值；不在此宣布26的真实类别。需要物体边界、可信投影对应、其他视角或人工可检查依据。',[file,FILES.verification,path.join(DATA,'results/object_verify15/reference_frozen.json')]);
}
// 10. Offline protocol implementation, distinguished from visual validation.
{
 const s=base('Protocol v2 separates four types of evidence',10,'Implemented offline. Each stage keeps its own evidence and uncertainty.');
 table(s,[
  ['Record','Meaning'],
  ['Visible number','Read digits and a separate number box'],
  ['Physical candidate','Visible object region, parts and supported category'],
  ['Number-to-object binding','Traceable support for assigning a number to a physical candidate'],
  ['Spatial condition','A separate target, direction or room-membership assessment'],
 ],64,174,1152,327,[328,824],25);
 text(s,'19 fixed synthetic cases passed. Latest offline test record: 99/99.',64,533,1152,67,29,{bold:true,color:C.accent});
 text(s,'Real binding-support registry is empty. This revision added 0 VLM API calls.',64,612,1152,42,24,{color:C.muted});
 notes(s,'object_protocol_v2.py已实现四层记录分离、合法不适用分支、逐行故障隔离和依赖冲突处理。编号可读、落在候选框内、靠近物体，都不能单独授权绑定。supported需要外置可追溯支持登记，模型不能自行创建可信来源。当前真实支持登记表为空，scene_count=null，id_merge_allowed=false。原96项测试后因人工草稿完整性提示问题增加3项回归，最新记录99项通过。19个固定合成分支也全部通过。这只验证协议处理逻辑，不表示视觉准确率改善，未对旧实验重评分。',[FILES.protocol,FILES.revision,path.join(DATA,'object_protocol_v2.py')]);
}
// 11. What the metadata audit actually obtained and what remains unavailable.
{
 const s=base('Metadata availability and image correspondence',11,'Author prediction attributes retrieved and inspected on CPU');
 table(s,[
  ['Available','What it supports','Still missing'],
  ['1.25 MB instance attributes','Predicted class, 3D center and size','Verified JPEG number-to-instance mapping'],
  ['Author evaluation code','Instance-index tracing','Visible per-frame masks and projection checks'],
  ['Image archives checked','Marked JPG inputs','Linked geometry, calibration and occlusion evidence'],
 ],64,174,1152,323,[315,390,447],24);
 text(s,'3D attributes do not establish visible pixel ownership.',64,535,1152,70,30,{bold:true,color:C.accent});
 text(s,'Region-assisted comparison remains pending. Large reconstruction packages were not downloaded.',64,613,1152,45,24,{color:C.muted});
 notes(s,'已下载并在CPU安全解析1,248,362字节预测属性文件，含312场景，哈希与作者及上游一致。记录了类别列表长度和locs截断长度不一致的结构问题。预测类别与3D框不是人工真值；具体类别保存在NOT_BLIND侧车，不提供给尚在标注的使用者。已通过HTTP Range读取图片ZIP中心目录，发现的文件均是JPG，没有mask/pose/depth/intrinsics旁车。没有下载约576MB的mask包、约19.3GB的图像深度位姿包或约6.1GB几何包。仍缺实例点mask、同点序几何、对应帧标定/变换、遮挡处理和JPEG编号渲染对应验证。本轮元数据及协议工作没有新增VLM调用。',[FILES.metadata,path.join(DATA,'results/protocol_revision_v2/metadata_audit.json'),'https://arxiv.org/html/2501.01428v2#S4.SS1']);
}
// 12. Current human-review state, not a completed annotation result.
{
 const s=base('Human review: one partial frame received',12,'4 original frames and 5 target numbers. Latest submission: 20 October.');
 table(s,[
  ['Frame','Target number(s)','Current status'],
  ['H01: bedroom 2081','2, 26','Partial. Revise object boxes and number boxes.'],
  ['H02: bedroom 2554','59','Not yet filled'],
  ['H03: kitchen 1657','23','Not yet filled'],
  ['H04: kitchen 2033','23','Not yet filled'],
 ],64,174,1152,330,[365,237,550],25,[1]);
 text(s,'1 partial draft received. No frame is marked complete.',64,533,1152,42,29,{bold:true,color:C.accent});
 text(s,'24 completion issues include missing fields and unfilled frames.',64,585,1152,35,24,{color:C.muted});
 text(s,'Prior exposure to model results and feedback limits blinding.',64,630,1152,32,24,{color:C.amber});
 notes(s,'使用离线页面展示4张原始JPEG，含5个待核编号。已接收学生本人填写的一份草稿，逐字节保存原文件和哈希，没有替学生改分类、坐标和归属。只有H01有5个候选的部分内容；H02-H04未填，四帧reviewed均false，因此没有完成记录或人工核验成功率。C2-C5主要框了红色数字，需要区分物理候选范围和数字框。ID2缺数字框与可见性依据，ID26缺数字框与绑定依据。24条是完成性缺项，不是24个视觉错误。使用者已看过先前结果及本反馈，所以称有先前接触的人工复核，不称完全盲核。空间条件可保持本轮未核验。',[FILES.revision,FILES.feedback,FILES.manifest]);
}
// 13. The immediate, finite next checkpoint.
{
 const s=base('Next checkpoint: four completed frame reviews',13,'A completed review can retain uncertain associations');
 table(s,[
  ['Step','Required record'],
  ['Revise H01','Separate physical regions from number boxes. Add missing ID 2/26 evidence.'],
  ['Complete H02-H04','Review ID 59 and both ID 23 frames. Preserve uncertainty with reasons.'],
  ['Export and inspect','Check completeness, image identity and the basis for each association.'],
  ['Curate supported records','Admit traceable evidence only. Keep unsupported associations unresolved.'],
 ],64,174,1152,342,[300,852],25);
 text(s,'Spatial conditions may remain “not assessed” in this checkpoint.',64,549,1152,69,29,{bold:true,color:C.accent});
 text(s,'Completeness and software checks do not establish visual truth.',64,625,1152,34,24,{color:C.muted});
 notes(s,'当前最优先是由本人补齐已有记录。物体框覆盖可辨认的物体或可见部分，数字单独画框，不推断不可见完整轮廓。数字落在桌面或坐垫上的位置说明不能独立证明作者实例编号归属。无法确认时选择有歧义或无法建立并写原因，这也是有效完成。逐帧复核后导出完成JSON，再检查来源与依据。保持旧草稿与修订版，不自动把字段齐全升级为可信绑定，不据此生成全场景数量。',[FILES.feedback,FILES.protocol,path.join(DATA,'results/protocol_revision_v2/human_review/instructions.txt')]);
}
// 14. Conditional evaluation plan, separated from completed work.
{
 const s=base('Research question and evaluation gates',14);
 text(s,'Can object-level evidence checks reduce unsupported bindings\nwhile retaining clear objects at a low API cost?',64,151,1152,100,32,{bold:true,color:C.accent});
 table(s,[
  ['Stage','Required evidence','Measurements'],
  ['Current development','Reviewed single-frame candidates','Correct retention, unsupported promotion and unresolved cases'],
  ['Region comparison, if feasible','Validated object-region correspondence','Original image vs image with reliable region support'],
  ['New-scene evaluation','Frozen protocol and separate scenes','Errors, coverage, latency and all-call cost'],
 ],64,278,1152,309,[242,410,500],24);
 text(s,'Generalization and counting gains remain untested.',64,619,1152,42,28,{bold:true,color:C.amber});
 const recentCost=diag.total_estimated_cny+verify.summary.total_estimated_cny_uncached;
 notes(s,'近期新增两轮实验共27次真实调用，标价估算合计'+money(recentCost)+'元，不包括10月17日的配对实验。协议v2和人工界面阶段新增模型调用为0。当前研究验收范围收窄到可定位的单帧对象证据。先检查正确候选保留、无依据肯定、未决和接口失败。只有得到可核验区域后才开展原图与区域辅助对照。若人也无法稳定建立ID归属，保持该映射未决，并以可定位物理候选为近期对象。方法和协议冻结后，再在不同场景评估，包含所有失败/未决，记录完整成本。目前没有可信的补漏成功率、新场景效果或最终计数提升。',[FILES.diagnostic,FILES.verification,FILES.revision,FILES.metadata]);
}

// Keep historical material first and move the original detailed pilot appendix last.
const newIds=P.slides.items.map(slideAnchor).filter(id=>!initialSlides.includes(id));
P.slides.reorder([...initialSlides.slice(0,6),...newIds,appendixId]);
if(P.slides.items.length!==15)throw new Error('Expected 15 slides');
await fs.mkdir(path.join(BUILD,'previews'),{recursive:true});
for(const [i,s]of P.slides.items.entries()){
 const stem=`slide-${String(i+1).padStart(2,'0')}`;
 const b=await P.export({slide:s,format:'png',scale:1});
 await fs.writeFile(path.join(BUILD,'previews',stem+'.png'),new Uint8Array(await b.arrayBuffer()));
 const l=await s.export({format:'layout'});
 await fs.writeFile(path.join(BUILD,'previews',stem+'.layout.json'),await l.text());
 console.log('rendered',i+1);
}
const candidatePath=path.join(BUILD,'draft.pptx');
await(await PresentationFile.exportPptx(P)).save(candidatePath);
execFileSync(path.join(RUNTIME,'python/bin/python3'),[path.join(BUILD,'preserve_chart_package.py'),backup,candidatePath],{stdio:'inherit'});
const finalPath=path.join(ROOT,'outputs/STAT3799_Progress_Update_2026-10-22_Updated.pptx');
const tableSlides=[4,5,6,7,8,10,11,12,13,14,15];
const result=await finalizePresentation({
 workspaceDir:ROOT,candidatePath,finalPath,
 pythonExecutable:path.join(RUNTIME,'python/bin/python3'),
 integrityValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_package_integrity.py'),
 layoutValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_layout_geometry.py'),
 layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-heading-fit',...tableSlides.flatMap(n=>['--require-native-table-slide',String(n)])],
 explicitTotalSlideCount:15,
 requiredNativeTableOwnerSlides:tableSlides,requiredNativeChartOwnerSlides:[4],
 fontPolicy:{basis:'reference',families:['Arial'],referencePath:backup,referenceSha256:sourceHash},
 verifyArtifactToolImport:true,
 receiptPath:path.join(BUILD,'validation.json')
});
await fs.writeFile(path.join(BUILD,'edit_manifest.json'),JSON.stringify({source:SOURCE,sourceSha256:sourceHash,backup,finalPath,slideCount:15,updatedThrough:'2026-10-22',sources:FILES,changedOriginalSlides:[1,2,3,4,5,6,10],removedSupersededOriginalSlides:[7,8,9],visualInspectionPending:true},null,2));
console.log(JSON.stringify({finalPath,slides:P.slides.items.length,warnings:result.presentationLayout?.warnings}));
