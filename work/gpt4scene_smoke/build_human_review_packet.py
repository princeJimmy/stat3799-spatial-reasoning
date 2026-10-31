#!/usr/bin/env python3
"""Build a local-only, unannotated packet for a real person's object review."""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/protocol_revision_v2/human_review"
SPECS = [
    ("H01", "scene0353_00", 2081, [2, 26], "How many chairs are in the room?", "房间里有多少把椅子？"),
    ("H02", "scene0353_00", 2554, [59], "How many chairs are in the room?", "房间里有多少把椅子？"),
    ("H03", "scene0011_00", 1657, [23], "How many brown chairs are on the left of the brown table?", "棕色桌子左边有多少把棕色椅子？"),
    ("H04", "scene0011_00", 2033, [23], "How many brown chairs are on the left of the brown table?", "棕色桌子左边有多少把棕色椅子？"),
]


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "images").mkdir(exist_ok=True)
    images, cases, embedded = [], [], {}
    for case_id, scene, frame, ids, question, chinese in SPECS:
        source = ROOT / "data/images_2D/val/2D_image_mark_val_64imgs" / scene / f"{frame}.jpg"
        data = source.read_bytes()
        width, height = Image.open(source).size
        name = f"{case_id}_{scene}_{frame}.jpg"
        destination = OUT / "images" / name
        shutil.copyfile(source, destination)
        info = {"case_id": case_id, "scene_id": scene, "frame_id": frame,
                "image_path": f"images/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data), "width": width, "height": height,
                "source_relative_path": str(source.relative_to(ROOT)), "target_ids": ids,
                "question": question, "question_zh": chinese}
        images.append(info)
        embedded[case_id] = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        cases.append({"case_id": case_id, "image_sha256": info["sha256"],
                      "candidates": [], "no_localizable_candidate": False,
                      "no_candidate_reason": "", "targets": [
                          {"target_id": n, "digit_visibility": "unanswered", "marker_bbox": None,
                           "digit_evidence": "", "binding_status": "unanswered", "candidate_ids": [],
                           "binding_evidence": "", "binding_uncertainty_reason": ""} for n in ids],
                      "reviewed": False, "notes": ""})
    manifest = {"schema_version": "human_object_review_manifest_v2", "images": images,
                "pixel_policy": "Exact original full-frame JPEG bytes; no added boxes, labels, masks or answers.",
                "bbox_policy": "[x1,y1,x2,y2] original image pixels; visible physical region only, not a segmentation mask or inferred full extent.",
                "selection_notice": "Target images and IDs are fixed before human annotation; selection is not a random sample.",
                "reference_status": "No human object judgments exist in the blank packet."}
    write_json(OUT / "manifest.json", manifest)
    manifest_sha = hashlib.sha256((OUT / "manifest.json").read_bytes()).hexdigest()
    blank = {"schema_version": "human_object_review_v2", "manifest_sha256": manifest_sha,
             "status": "pending_human_review",
             "reviewer": {"participant_id": "reviewer_self", "prior_exposure": "seen_prior_results",
                          "human_confirmation": False},
             "review_mode": "independent_human_review_with_prior_exposure",
             "created_at": None, "updated_at": None, "completed_at": None,
             "audit_log": [{"event": "prior_exposure_default", "value": "seen_prior_results",
                            "source": "User stated they will annotate and have seen previous results; no object judgment was supplied.",
                            "at": None}],
             "cases": cases,
             "limitations": ["Self-reported human annotation is not authenticated identity.",
                             "Prior exposure to previous results prevents claiming a fully blind review.",
                             "User-drawn bounding boxes are visible-region rectangles, not author-provided instance masks."]}
    write_json(OUT / "blank_template.json", blank)
    payload = {"manifest": manifest, "template": blank, "images": embedded}
    html = HTML.replace("__PACKET_JSON__", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"))
    (OUT / "human_review.html").write_text(html, encoding="utf-8")
    (OUT / "instructions.txt").write_text(INSTRUCTIONS, encoding="utf-8")
    print(json.dumps({"directory": str(OUT), "cases": len(cases), "targets": sum(len(c["targets"]) for c in cases),
                      "html_bytes": (OUT / "human_review.html").stat().st_size,
                      "manifest_sha256": manifest_sha}, ensure_ascii=False))


INSTRUCTIONS = """人工对象证据复核（4 张原始完整单帧，5 个待核数字）

状态：等待真实使用者填写；模板中没有任何对象判断。
使用者已说明自己看过此前结果，因此本轮是“人工独立复核（已看过此前结果）”，不是完全盲核。
界面不展示旧模型分类、解释、建议答案、参考数量或助手盲审答案。

打开 human_review.html 即可离线填写。图片已内嵌，无需服务器、账户或网络，不调用模型。
如果直接打开本地文件受浏览器限制，可在本目录运行：python3 -m http.server 8765 --bind 127.0.0.1
然后在浏览器打开 http://127.0.0.1:8765/human_review.html 。此服务器只绑定本机。

操作顺序：
1. 先观察整帧，为与待核数字可能相关的可见物理对象画框，生成局部候选 C1、C2 等。
   画框只覆盖可见区域。矩形是人工可见区域框，不是分割掩码，也不能外推被遮挡物体的完整范围。
   候选类别可填“椅子／非椅子／不能确定”，必须填写实际可见依据。
   允许一个数字关联多个可能候选；不要为了数字找对象而预设物体类别。
2. 独立判断每个数字是否可见；清楚可见时用“框数字”标出数字本身，并描述读数依据。
3. 再判断数字与候选的归属关系。“确定”必须选择一个候选，并提供能检查的归属依据。
   编号靠近、重叠某物体，不足以证明它属于该物体。可用“归属有歧义”“无法建立归属”。
   数字不可见时用“归属不适用”。无法确认时不强行选择答案。
4. 原问题只用于可选的空间条件核验，本轮不回答数量。不判断空间条件时保持“本轮未核验”。
   可分别写明参照物、方向或颜色等条件无法确定；不要因为画外可能还有物体否定可见对象本身。
5. 每帧完成后勾选“我已逐项复核这一帧”。四张图片分开标注，不把某帧结论自动复制到另一帧。
6. 最后确认“这些对象判断由我本人根据图片填写”，再导出完成记录。未填完可随时导出草稿。

草稿只尝试保存到当前浏览器的本地存储。请另行导出 JSON 备份；不同浏览器/文件路径不一定共享草稿。
“导入 JSON”可恢复草稿或完成记录；导入本身不会改变已经记录的对象判断。
“清空本机草稿”会要求确认。文件不会自动上传到任何服务。

交付：将导出的 human_object_review_complete_*.json 文件放回项目或发给项目负责人。
可在本目录执行 python3 validate_review.py 导出文件.json 来校验。
校验只核查字段、图像哈希与逻辑约束，无法认证填写者是否真人，也不证明视觉判断正确。

文件：
- human_review.html：含原图的离线标注界面。
- images/：原始 JPEG 副本，字节未修改。
- manifest.json：选图、尺寸、来源路径、SHA-256。
- blank_template.json：完全未标注的 JSON 模板，status=pending_human_review。
- validate_review.py：导入结果校验，完成记录必须通过全部必填与逐行规则。

公开或分享前注意：标注文件含你填写的匿名代号、时间与个人备注；可使用不含姓名的代号。
"""


HTML = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; object-src 'none'; base-uri 'none'">
<title>人工对象证据复核</title>
<style>
:root{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;color:#17323d;background:#f1f5f6;font-size:15px;line-height:1.55}*{box-sizing:border-box}body{margin:0}header{padding:24px 30px 20px;background:#103b48;color:#fff}h1{font-size:26px;margin:0 0 5px}h2{font-size:18px;margin:0 0 10px}h3{font-size:15px;margin:0 0 9px}p{margin:6px 0 12px}.sub{color:#d1e4e8;font-size:14px}.topbar{display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:16px 28px;background:white;border-bottom:1px solid #d6e1e4}.topbar label{display:flex;gap:8px;align-items:center}.layout{display:grid;grid-template-columns:minmax(500px,1.45fr) minmax(390px,1fr);gap:20px;padding:22px 28px}.panel{background:white;border:1px solid #d8e2e5;border-radius:12px;padding:18px;margin-bottom:16px}.sticky{position:sticky;top:15px;align-self:start}.notice{background:#edf5f6;border-left:4px solid #207b8a;padding:12px 14px;border-radius:4px;margin-bottom:14px}.warning{background:#fff6e7;border-left-color:#d38a1c}.muted{font-size:13px;color:#59717b}.badge{background:#def0ef;color:#1a625b;border-radius:20px;padding:3px 9px;font-size:12px}.row{display:flex;gap:9px;align-items:center;flex-wrap:wrap;margin:9px 0}button{font:inherit;cursor:pointer;border:1px solid #c6d7dc;border-radius:7px;padding:8px 12px;background:#fff;color:#17323d}button:hover{background:#edf5f6}button:disabled{cursor:not-allowed;opacity:.5}.primary{background:#146779;color:white;border-color:#146779}.primary:hover{background:#104e5d}.active{border-color:#146779;background:#e1f1f4;color:#104e5d}.danger{color:#a64133}.small{font-size:12px;padding:4px 8px}input[type=text],select,textarea{font:inherit;border:1px solid #c4d4da;border-radius:6px;padding:8px;width:100%;background:white;color:#17323d}textarea{resize:vertical;min-height:62px}input[type=checkbox]{accent-color:#146779;width:17px;height:17px;vertical-align:middle}label.field{display:block;margin:10px 0}label.field>span{font-size:13px;display:block;margin-bottom:4px;color:#49646e}.half{display:grid;grid-template-columns:1fr 1fr;gap:12px}.canvas-wrap{background:#0b1d25;border-radius:9px;overflow:auto}canvas{display:block;width:100%;height:auto;touch-action:none;cursor:crosshair}.legend{display:flex;gap:15px;font-size:12px;margin-top:8px}.linegreen{color:#007d65}.linegold{color:#a87300}.object-card{border:1px solid #dbe5e8;border-radius:8px;padding:13px;margin:12px 0}.object-card h3{display:flex;justify-content:space-between;align-items:center}.footer{padding:0 28px 28px}.status{min-height:24px;color:#3d626d;font-size:13px}.errors{color:#a43e2f;font-size:13px;white-space:pre-line}.hidden{display:none}.checkline{display:flex;gap:10px;align-items:flex-start;margin:12px 0}.checkline input{flex:none;margin-top:4px}.target-options{display:flex;gap:12px;flex-wrap:wrap;padding:6px 0}.target-options label{font-size:14px}.progress{font-variant-numeric:tabular-nums}.hint{font-size:13px;color:#657b84}.nav{display:flex;gap:8px}.nav button{min-width:64px}.casehead{display:flex;justify-content:space-between;align-items:center;gap:12px}.image-title{font-size:13px;letter-spacing:.03em;color:#58737c}.full-image{display:none}.zoombar{display:flex;justify-content:space-between;align-items:center;gap:12px}.empty{padding:15px;background:#f6f8f9;border-radius:6px;color:#69818a;font-size:13px}details{margin:8px 0}summary{cursor:pointer;color:#1c6473}.scope-note{font-size:12px;color:#657b84}@media(max-width:1050px){.layout{grid-template-columns:1fr;padding:15px}.sticky{position:static}.topbar{padding:12px 15px}.footer{padding:0 15px 20px}header{padding:20px}.half{grid-template-columns:1fr}}@media print{header,.topbar,.footer,button{display:none}.layout{display:block}.sticky{position:static}.panel{break-inside:avoid}}
</style></head><body>
<header><h1>人工对象证据复核</h1><div class="sub">4 张原始完整单帧 · 5 个待核数字 · 本机离线保存</div></header>
<section class="topbar">
<label>匿名代号 <input id="participant" type="text" maxlength="80" style="width:160px"></label>
<label>是否看过此前结果 <select id="exposure" style="width:240px"><option value="seen_prior_results">已看过此前结果</option><option value="not_seen_prior_results">未看过此前结果</option><option value="unsure">不确定</option></select></label>
<span id="modeBadge" class="badge"></span><span id="progress" class="progress muted"></span>
</section>
<main class="layout">
<section class="sticky">
<div class="notice" id="exposureNotice"></div>
<div class="panel">
<div class="casehead"><h2 id="caseTitle"></h2><div class="nav"><button id="prev">← 上一帧</button><button id="next">下一帧 →</button></div></div>
<p class="image-title" id="imageInfo"></p>
<div class="notice warning">先标物理候选，再判断数字归属。数字可读或靠近某物体，不等于它属于该物体。无法确认的映射保留未决。</div>
<div class="row"><button id="drawCandidate" class="primary">＋ 框一个物理候选</button><button id="cancelDraw">取消框选</button><button id="toggleBoxes">隐藏标注框</button></div>
<div class="status" id="drawStatus">点击“框一个物理候选”，在图上拖动。</div>
<div class="canvas-wrap" id="canvasWrap"><canvas id="canvas" width="1296" height="968" aria-label="完整原始标记帧；鼠标或触屏拖动绘制可见区域"></canvas></div>
<div class="zoombar"><div class="legend"><span class="linegreen">绿色：物理候选</span><span class="linegold">橙色：数字区域</span></div><button id="zoom" class="small">按原始像素查看</button></div>
<p class="muted">矩形只表示<strong>可见区域</strong>，不是分割掩码或被遮挡物体的完整轮廓。图片保留原始 1296 × 968 像素；本页不会上传图像。</p>
<details><summary>查看问题与范围说明（不回答数量）</summary><p id="question"></p><p class="muted">问题用于可选的空间条件核验。类别、编号归属和是否满足题目范围分别记录；不因画外可能还有物体而否定当前可见对象。</p></details>
</div>
<div class="panel"><h2>记录与导出</h2><p class="muted">草稿尝试保存在当前浏览器。建议随时导出备份；导入可在另一台电脑恢复。</p>
<div class="row"><button id="exportDraft">导出草稿 JSON</button><button id="importButton">导入 JSON</button><input id="importFile" type="file" accept="application/json,.json" hidden><button id="reset" class="danger small">清空本机草稿</button></div>
<label class="checkline"><input type="checkbox" id="humanConfirm"><span>这些对象判断由我本人根据图片填写。我理解是否看过旧结果会影响复核的独立性。</span></label>
<button id="exportComplete" class="primary">校验并导出完成记录</button><div id="exportErrors" class="errors" role="alert"></div><div id="saveStatus" class="status" role="status"></div>
</div>
</section>
<section>
<div class="panel"><h2>1　物理候选</h2><p class="muted">先框出与待核数字可能相关的可见物体，再自由判断类别。不同物体用不同局部候选，不把印刷数字当成物体。</p>
<div id="candidates"></div>
<label class="checkline"><input id="noCandidate" type="checkbox"><span>本帧没有能明确定位的相关物理候选</span></label>
<label class="field hidden" id="noCandidateReasonField"><span>为什么无法定位候选？</span><textarea id="noCandidateReason" placeholder="描述遮挡、画面内容或定位困难，不写猜测的答案"></textarea></label>
</div>
<div class="panel"><h2>2　数字与归属</h2><p class="muted">分别判断数字是否可见、能否对应某个物体。归属不能仅依靠编号与物体距离近；请写可检查的视觉依据。</p><div id="targets"></div></div>
<div class="panel"><h2>3　复核本帧</h2><label class="field"><span>其他疑点或备注（可选）</span><textarea id="caseNotes" placeholder="例如参照物不明确；请不要填全场景数量"></textarea></label>
<label class="checkline"><input type="checkbox" id="caseReviewed"><span>我已逐项复核这一帧；无法判断的内容已经明确标为未决或不适用。</span></label><div id="caseErrors" class="errors" role="alert"></div>
<button id="checkCase">检查本帧必填项</button></div>
</section>
</main><footer class="footer muted">本工具只记录人的判断。自报“本人填写”不是身份认证；通过字段校验也不代表视觉结论正确。</footer>
<script id="packet" type="application/json">__PACKET_JSON__</script>
<script>
'use strict';
const PACKET=JSON.parse(document.getElementById('packet').textContent);
const KEY='human_object_review_v2_'+PACKET.template.manifest_sha256;
const clone=x=>JSON.parse(JSON.stringify(x)); const now=()=>new Date().toISOString();
let data=clone(PACKET.template), active=0, drawMode=null, start=null, drag=null, showBoxes=true, nativeZoom=false, currentImage=null;
const $=id=>document.getElementById(id), ctx=$('canvas').getContext('2d');
const images={}; for(const [id,src] of Object.entries(PACKET.images)){const im=new Image();im.src=src;images[id]=im;}
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cur=()=>data.cases[active], spec=()=>PACKET.manifest.images[active];
function save(message='已在本机保存草稿'){data.updated_at=now();if(!data.created_at)data.created_at=data.updated_at;
 data.status='pending_human_review';data.completed_at=null;try{localStorage.setItem(KEY,JSON.stringify(data));$('saveStatus').textContent=message+' · '+new Date().toLocaleTimeString();}catch(e){$('saveStatus').textContent='浏览器不允许本地自动保存，请导出 JSON 备份。';}updateProgress();}
function markEdited(){cur().reviewed=false;$('caseReviewed').checked=false;save();}
function mode(){return data.reviewer.prior_exposure==='not_seen_prior_results'?'independent_human_review_no_reported_prior_exposure':'independent_human_review_with_prior_exposure';}
function exposureUI(){data.review_mode=mode();const exposed=data.reviewer.prior_exposure==='seen_prior_results';$('modeBadge').textContent=exposed?'人工独立复核 · 已看过此前结果':data.reviewer.prior_exposure==='not_seen_prior_results'?'人工独立复核 · 自报未看过此前结果':'人工独立复核 · 旧结果接触情况不确定';$('exposureNotice').textContent=exposed?'你已说明看过此前结果。本轮记录为“人工独立复核（已看过此前结果）”，不能称为完全盲核。此页不展示旧模型答案。':'此页不展示旧模型答案。接触过旧结果会影响复核独立性，请如实记录；界面不会把你的选择自动当作已验证的身份或盲法。';}
function updateProgress(){$('progress').textContent='已复核 '+data.cases.filter(x=>x.reviewed).length+' / '+data.cases.length+' 帧';}
function selectHTML(values,value){return values.map(([v,l])=>`<option value="${v}" ${v===value?'selected':''}>${l}</option>`).join('');}
function bboxLabel(b){return b?'['+b.join(', ')+']':'未框选';}
function render(){const c=cur(),s=spec();$('participant').value=data.reviewer.participant_id;$('exposure').value=data.reviewer.prior_exposure;exposureUI();updateProgress();
 $('caseTitle').textContent=c.case_id+' / '+data.cases.length+' · 待核数字 '+s.target_ids.join('、');$('imageInfo').textContent=s.scene_id+' · 原始帧 '+s.frame_id+' · '+s.width+' × '+s.height;$('question').textContent=s.question+'（'+s.question_zh+'）';
 $('prev').disabled=active===0;$('next').disabled=active===data.cases.length-1;
 $('noCandidate').checked=c.no_localizable_candidate;$('noCandidateReason').value=c.no_candidate_reason;$('noCandidateReasonField').classList.toggle('hidden',!c.no_localizable_candidate);$('caseNotes').value=c.notes;$('caseReviewed').checked=c.reviewed;$('humanConfirm').checked=data.reviewer.human_confirmation;
 $('caseErrors').textContent='';$('exportErrors').textContent='';drawMode=null;start=null;drag=null;$('drawStatus').textContent='先观察完整单帧，再按需要框选可见区域。';
 renderCandidates();renderTargets();currentImage=images[c.case_id];if(currentImage.complete)draw();else currentImage.onload=draw;
}
function renderCandidates(){const c=cur();$('candidates').innerHTML=c.candidates.length?c.candidates.map((o,i)=>`<div class="object-card"><h3>${esc(o.local_id)} · 可见物理候选 <button class="small danger" data-delete-candidate="${i}">删除</button></h3><div class="row"><span class="muted">可见区域 ${bboxLabel(o.visible_bbox)}</span><button class="small" data-redraw-candidate="${i}">重画</button></div>
 <label class="field"><span>视觉类别</span><select data-candidate="${i}" data-field="category">${selectHTML([['unanswered','请选择'],['chair','椅子'],['not_chair','非椅子'],['uncertain','不能确定']],o.category)}</select></label>
 <label class="field"><span>自由类别描述（可选）</span><input type="text" data-candidate="${i}" data-field="free_label" value="${esc(o.free_label)}" placeholder="根据可见外形填写，不猜编号含义"></label>
 <label class="field"><span>可检查的可见依据（必填）</span><textarea data-candidate="${i}" data-field="visible_evidence" placeholder="写形状、部件、相对位置等肉眼可检查的信息">${esc(o.visible_evidence)}</textarea></label>
 <label class="field"><span>类别未决的具体原因（类别不确定时必填）</span><textarea data-candidate="${i}" data-field="category_uncertainty_reason">${esc(o.category_uncertainty_reason)}</textarea></label>
 <details><summary>可选：题目空间条件</summary><label class="field"><span>是否满足问题限定范围</span><select data-candidate="${i}" data-field="scope_status">${selectHTML([['not_assessed','本轮未核验空间条件'],['satisfies','满足'],['does_not_satisfy','不满足'],['uncertain','不能确定'],['not_applicable','不适用']],o.scope_status)}</select></label><label class="field"><span>空间条件的证据或原因</span><textarea data-candidate="${i}" data-field="scope_reason">${esc(o.scope_reason)}</textarea></label><p class="scope-note">类别与空间范围分别判断，不要求给出任何数量。</p></details></div>`).join(''):'<div class="empty">尚无候选。请在完整原图上框选；若确实无法定位，请勾选下方选项并说明原因。</div>';
 $('candidates').querySelectorAll('[data-candidate]').forEach(el=>el.addEventListener('input',()=>{c.candidates[+el.dataset.candidate][el.dataset.field]=el.value;markEdited();}));
 $('candidates').querySelectorAll('[data-delete-candidate]').forEach(el=>el.onclick=()=>{const index=+el.dataset.deleteCandidate,id=c.candidates[index].local_id;if(!confirm('删除 '+id+'？相关数字的候选选择也会清除。'))return;c.candidates.splice(index,1);c.targets.forEach(t=>{if(t.candidate_ids.includes(id)){t.candidate_ids=t.candidate_ids.filter(x=>x!==id);t.binding_status='unanswered';}});markEdited();renderCandidates();renderTargets();draw();});
 $('candidates').querySelectorAll('[data-redraw-candidate]').forEach(el=>el.onclick=()=>setDraw({kind:'candidate',index:+el.dataset.redrawCandidate},'在完整图上重新框选 '+c.candidates[+el.dataset.redrawCandidate].local_id+' 的可见区域。'));
}
function renderTargets(){const c=cur();$('targets').innerHTML=c.targets.map((t,i)=>`<div class="object-card"><h3>待核数字 ${t.target_id}</h3>
 <label class="field"><span>数字本身是否可见？</span><select data-target="${i}" data-field="digit_visibility">${selectHTML([['unanswered','请选择'],['visible','可见且读数明确'],['not_visible','不可见'],['unclear','可见性或读数不确定']],t.digit_visibility)}</select></label>
 <div class="row"><button class="small" data-draw-marker="${i}">框数字 ${t.target_id}</button><span class="muted">${bboxLabel(t.marker_bbox)}</span>${t.marker_bbox?`<button class="small danger" data-clear-marker="${i}">清除数字框</button>`:''}</div>
 <label class="field"><span>数字可见性依据（必填）</span><textarea data-target="${i}" data-field="digit_evidence" placeholder="在哪个位置读到了什么；看不到时说明已检查范围或具体困难">${esc(t.digit_evidence)}</textarea></label>
 <label class="field"><span>数字与物理候选的归属关系</span><select data-target="${i}" data-field="binding_status">${selectHTML([['unanswered','请选择'],['clear','可以确定归属'],['uncertain','归属有歧义'],['unestablished','无法建立归属'],['not_applicable','不适用（数字不可见）']],t.binding_status)}</select></label>
 <span class="muted">可能归属的候选（确定时只能选一个；有歧义时可多选）</span><div class="target-options">${c.candidates.length?c.candidates.map(o=>`<label><input type="checkbox" data-binding-target="${i}" data-local-id="${esc(o.local_id)}" ${t.candidate_ids.includes(o.local_id)?'checked':''}> ${esc(o.local_id)}</label>`).join(''):'<span class="muted">尚无物理候选</span>'}</div>
 <label class="field"><span>归属的可检查依据（确定或有歧义时必填）</span><textarea data-target="${i}" data-field="binding_evidence" placeholder="区分可见关联证据与仅仅邻近／重叠的推测">${esc(t.binding_evidence)}</textarea></label>
 <label class="field"><span>未决／不适用的具体原因（归属非确定时必填）</span><textarea data-target="${i}" data-field="binding_uncertainty_reason">${esc(t.binding_uncertainty_reason)}</textarea></label></div>`).join('');
 $('targets').querySelectorAll('[data-target]').forEach(el=>el.addEventListener('input',()=>{const t=c.targets[+el.dataset.target];t[el.dataset.field]=el.value;markEdited();}));
 $('targets').querySelectorAll('[data-binding-target]').forEach(el=>el.onchange=()=>{const t=c.targets[+el.dataset.bindingTarget];t.candidate_ids=[...$('targets').querySelectorAll(`[data-binding-target="${el.dataset.bindingTarget}"]:checked`)].map(x=>x.dataset.localId);markEdited();});
 $('targets').querySelectorAll('[data-draw-marker]').forEach(el=>el.onclick=()=>setDraw({kind:'marker',index:+el.dataset.drawMarker},'框出数字 '+c.targets[+el.dataset.drawMarker].target_id+' 本身，不框附近物体。'));
 $('targets').querySelectorAll('[data-clear-marker]').forEach(el=>el.onclick=()=>{c.targets[+el.dataset.clearMarker].marker_bbox=null;markEdited();renderTargets();draw();});
}
function setDraw(mode,message){drawMode=mode;showBoxes=true;$('toggleBoxes').textContent='隐藏标注框';$('drawStatus').textContent=message;start=null;drag=null;draw();}
function box(b,color,label){ctx.strokeStyle=color;ctx.lineWidth=3;ctx.strokeRect(b[0],b[1],b[2]-b[0],b[3]-b[1]);if(label){ctx.font='bold 21px sans-serif';const width=ctx.measureText(label).width+12;const y=Math.max(0,b[1]-29);ctx.fillStyle=color;ctx.fillRect(b[0],y,width,28);ctx.fillStyle='#fff';ctx.fillText(label,b[0]+6,y+21);}}
function draw(){if(!currentImage||!currentImage.complete)return;ctx.clearRect(0,0,1296,968);ctx.drawImage(currentImage,0,0);if(showBoxes){cur().candidates.forEach(o=>box(o.visible_bbox,'#00846b',o.local_id));cur().targets.forEach(t=>{if(t.marker_bbox)box(t.marker_bbox,'#bd8100','ID '+t.target_id);});}if(start&&drag)box(rect(start,drag),'#1687e3','');}
function point(event){const r=$('canvas').getBoundingClientRect();return [Math.max(0,Math.min(1296,Math.round((event.clientX-r.left)*1296/r.width))),Math.max(0,Math.min(968,Math.round((event.clientY-r.top)*968/r.height)))];}
function rect(a,b){return [Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];}
$('canvas').addEventListener('pointerdown',e=>{if(!drawMode)return;start=point(e);drag=start;$('canvas').setPointerCapture(e.pointerId);});
$('canvas').addEventListener('pointermove',e=>{if(!start)return;drag=point(e);draw();});
$('canvas').addEventListener('pointerup',e=>{if(!start||!drawMode)return;const b=rect(start,point(e));start=null;drag=null;if(b[2]-b[0]<4||b[3]-b[1]<4){$('drawStatus').textContent='框太小，请重新拖动（至少 4 × 4 原始像素）。';draw();return;}const c=cur();if(drawMode.kind==='marker')c.targets[drawMode.index].marker_bbox=b;else if(drawMode.index!==undefined)c.candidates[drawMode.index].visible_bbox=b;else{const next=Math.max(0,...c.candidates.map(x=>Number(x.local_id.slice(1))))+1;c.candidates.push({local_id:'C'+next,visible_bbox:b,category:'unanswered',free_label:'',visible_evidence:'',category_uncertainty_reason:'',scope_status:'not_assessed',scope_reason:'本轮未核验空间条件'});c.no_localizable_candidate=false;$('noCandidate').checked=false;$('noCandidateReasonField').classList.add('hidden');}drawMode=null;markEdited();renderCandidates();renderTargets();$('drawStatus').textContent='区域已记录。请填写对应判断和可检查依据。';draw();});
$('canvas').addEventListener('pointercancel',()=>{start=null;drag=null;draw();});
const has=x=>typeof x==='string'&&x.trim().length>0;
function validBox(b,s){return Array.isArray(b)&&b.length===4&&b.every(Number.isInteger)&&b[0]>=0&&b[1]>=0&&b[2]<=s.width&&b[3]<=s.height&&b[2]>b[0]&&b[3]>b[1];}
function errorsFor(c,s,requireReviewed=false){const e=[],prefix=c.case_id; const ids=c.candidates.map(x=>x.local_id);
 if(!c.candidates.length&&(!c.no_localizable_candidate||!has(c.no_candidate_reason)))e.push(prefix+'：请框选候选，或明确无法定位并说明原因。');
 if(c.candidates.length&&c.no_localizable_candidate)e.push(prefix+'：已有物理候选，不能同时选择“没有可定位候选”。');
 if(new Set(ids).size!==ids.length)e.push(prefix+'：局部候选编号重复。');
 c.candidates.forEach(o=>{const p=prefix+' '+o.local_id;if(!/^C[1-9][0-9]*$/.test(o.local_id))e.push(p+'：候选编号格式无效。');if(!validBox(o.visible_bbox,s))e.push(p+'：物理候选区域无效。');if(!['chair','not_chair','uncertain'].includes(o.category))e.push(p+'：请选择视觉类别。');if(!has(o.visible_evidence))e.push(p+'：缺少可见依据。');if(o.category==='uncertain'&&!has(o.category_uncertainty_reason))e.push(p+'：请说明类别未决原因。');if(!['not_assessed','satisfies','does_not_satisfy','uncertain','not_applicable'].includes(o.scope_status)||!has(o.scope_reason))e.push(p+'：空间条件需有明确状态与原因。');});
 c.targets.forEach(t=>{const p=prefix+' 数字 '+t.target_id;if(!['visible','not_visible','unclear'].includes(t.digit_visibility))e.push(p+'：请选择数字可见性。');if(t.marker_bbox!==null&&!validBox(t.marker_bbox,s))e.push(p+'：数字框无效。');if(t.digit_visibility==='visible'&&!validBox(t.marker_bbox,s))e.push(p+'：可读数字需要标出位置。');if(t.digit_visibility==='not_visible'&&t.marker_bbox!==null)e.push(p+'：数字不可见时应清除数字框。');if(!has(t.digit_evidence))e.push(p+'：缺少数字可见性依据。');if(!['clear','uncertain','unestablished','not_applicable'].includes(t.binding_status))e.push(p+'：请选择归属状态。');if(!Array.isArray(t.candidate_ids)||t.candidate_ids.some(id=>!ids.includes(id))||new Set(t.candidate_ids).size!==t.candidate_ids.length)e.push(p+'：选择的候选不存在或重复。');if(t.binding_status==='clear'&&(t.digit_visibility!=='visible'||t.candidate_ids.length!==1||!has(t.binding_evidence)))e.push(p+'：确定归属需要可读数字、一个候选与归属依据。');if(t.binding_status==='uncertain'&&!has(t.binding_evidence))e.push(p+'：归属歧义需记录可检查的依据。');if(t.binding_status!=='clear'&&!has(t.binding_uncertainty_reason))e.push(p+'：请记录未决或不适用的原因。');if(['unestablished','not_applicable'].includes(t.binding_status)&&t.candidate_ids.length)e.push(p+'：无法建立归属／不适用时，请取消候选绑定。');if(t.digit_visibility==='not_visible'&&t.binding_status!=='not_applicable')e.push(p+'：数字不可见，归属应为不适用。');if(t.binding_status==='not_applicable'&&t.digit_visibility!=='not_visible')e.push(p+'：可见或不清楚的数字应判断归属，不能使用不适用。');});
 if(requireReviewed&&!c.reviewed)e.push(prefix+'：尚未确认已逐项复核本帧。');return e;}
function allErrors(){let e=[];if(!has(data.reviewer.participant_id))e.push('请填写匿名代号。');if(!['seen_prior_results','not_seen_prior_results','unsure'].includes(data.reviewer.prior_exposure))e.push('请记录是否看过此前结果。');if(!data.reviewer.human_confirmation)e.push('需要本人确认对象判断由自己填写。');data.cases.forEach((c,i)=>e.push(...errorsFor(c,PACKET.manifest.images[i],true)));return e;}
function download(obj,kind){const blob=new Blob([JSON.stringify(obj,null,2)+'\n'],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='human_object_review_'+kind+'_'+new Date().toISOString().replace(/[:.]/g,'-')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function importCheck(x){if(!x||x.schema_version!=='human_object_review_v2'||x.manifest_sha256!==PACKET.template.manifest_sha256)throw Error('版本或图像清单哈希不匹配。');if(!x.reviewer||!Array.isArray(x.audit_log)||!Array.isArray(x.cases)||x.cases.length!==4)throw Error('记录结构不完整。');for(let i=0;i<4;i++){const c=x.cases[i],t=PACKET.template.cases[i];if(c.case_id!==t.case_id||c.image_sha256!==t.image_sha256||!Array.isArray(c.candidates)||!Array.isArray(c.targets)||c.targets.length!==t.targets.length)throw Error('帧或图像哈希不匹配。');if(c.targets.some((v,j)=>v.target_id!==t.targets[j].target_id||!Array.isArray(v.candidate_ids)))throw Error('待核数字或候选列表不匹配。');if(c.candidates.some(o=>typeof o.local_id!=='string'||!validBox(o.visible_bbox,PACKET.manifest.images[i])))throw Error('候选结构或边框无效。');}return x;}
$('participant').oninput=()=>{data.reviewer.participant_id=$('participant').value;save();};
$('exposure').onchange=()=>{const prev=data.reviewer.prior_exposure;data.reviewer.prior_exposure=$('exposure').value;data.audit_log.push({event:'prior_exposure_changed',from:prev,to:data.reviewer.prior_exposure,at:now()});exposureUI();save();};
$('prev').onclick=()=>{if(active>0){active--;render();}};$('next').onclick=()=>{if(active<3){active++;render();}};
$('drawCandidate').onclick=()=>setDraw({kind:'candidate'},'在完整图上拖动，为一个可见物理候选画框。');
$('cancelDraw').onclick=()=>{drawMode=null;start=null;drag=null;$('drawStatus').textContent='框选已取消。';draw();};
$('toggleBoxes').onclick=()=>{showBoxes=!showBoxes;$('toggleBoxes').textContent=showBoxes?'隐藏标注框':'显示标注框';draw();};
$('zoom').onclick=()=>{nativeZoom=!nativeZoom;$('canvas').style.width=nativeZoom?'1296px':'100%';$('zoom').textContent=nativeZoom?'适应窗口宽度':'按原始像素查看';};
$('noCandidate').onchange=()=>{cur().no_localizable_candidate=$('noCandidate').checked;$('noCandidateReasonField').classList.toggle('hidden',!cur().no_localizable_candidate);markEdited();};
$('noCandidateReason').oninput=()=>{cur().no_candidate_reason=$('noCandidateReason').value;markEdited();};
$('caseNotes').oninput=()=>{cur().notes=$('caseNotes').value;markEdited();};
$('caseReviewed').onchange=()=>{if($('caseReviewed').checked){const e=errorsFor(cur(),spec());if(e.length){$('caseReviewed').checked=false;cur().reviewed=false;$('caseErrors').textContent=e.join('\n');return;}}cur().reviewed=$('caseReviewed').checked;$('caseErrors').textContent='';save();};
$('checkCase').onclick=()=>{const e=errorsFor(cur(),spec());$('caseErrors').textContent=e.length?e.join('\n'):'本帧字段检查通过。请确认已逐项复核。';};
$('humanConfirm').onchange=()=>{data.reviewer.human_confirmation=$('humanConfirm').checked;save();};
$('exportDraft').onclick=()=>{save();download(data,'draft');};
$('exportComplete').onclick=()=>{const e=allErrors();$('exportErrors').textContent=e.join('\n');if(e.length)return;const out=clone(data);out.status='complete';out.completed_at=now();out.updated_at=out.completed_at;download(out,'complete');$('saveStatus').textContent='完成记录已导出。请将 JSON 保存到项目目录供复核；没有自动上传。';};
$('importButton').onclick=()=>$('importFile').click();$('importFile').onchange=async()=>{const f=$('importFile').files[0];if(!f)return;try{const x=importCheck(JSON.parse(await f.text()));if(!confirm('导入会替换当前浏览器中的草稿。是否继续？'))return;data=x;data.audit_log.push({event:'imported_record',source_status:x.status,at:now()});active=0;save('已导入记录并保存为可编辑草稿');render();}catch(e){$('exportErrors').textContent='导入失败：'+e.message;}finally{$('importFile').value='';}};
$('reset').onclick=()=>{if(!confirm('清空当前浏览器的全部标注？已导出的 JSON 文件不会被删除。'))return;data=clone(PACKET.template);active=0;try{localStorage.removeItem(KEY);}catch(e){}render();$('saveStatus').textContent='本机草稿已清空；所有对象判断保持未填写。';};
try{const saved=localStorage.getItem(KEY);if(saved)data=importCheck(JSON.parse(saved));}catch(e){$('saveStatus').textContent='本机旧草稿无法恢复；请从导出的 JSON 恢复。';}
render();
</script></body></html>'''


if __name__ == "__main__":
    build()
