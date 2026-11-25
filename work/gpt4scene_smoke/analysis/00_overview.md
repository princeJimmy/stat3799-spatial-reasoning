# 项目与评测流程概览

审计日期：2026-11-02（Asia/Hong_Kong）。范围是当前项目的 `work/gpt4scene_smoke/`，上游 `work/literature_code/GPT4Scene-and-VLN-R1/` 只用于解释已有代码能力，其他下载的文献仓库不视为本项目实验。本文路径默认相对实验根目录。

## 实际模型与权重

- 已保存真实调用的模型均为北京API别名 **qwen3-vl-plus**；不是本地Qwen2-VL-7B。参数规模、底层基座架构、服务权重路径和精确快照版本均为**未知**。服务返回仍为同一别名，未锁定版本。
- 本地API基线没有加载微调权重。它是无任务示例的zero-shot视觉问答；B/C/D复核接收同题A的回答及检查点，属于多阶段条件推理，不是few-shot示例。
- 无本地训练记录、checkpoint、GPU推理或3D重建调用证据。旧输出的对象盲核与人工草稿不是训练数据。API模型自身的预训练/后训练数据及与ScanQA重叠情况为**未知**。
- 上游README另列Qwen2-VL-7B-Instruct和微调模型 `alexzyqi/GPT4Scene-qwen2vl_full_sft_mark_32_3D_img512`。上游eval配置的模型路径是 `models_output/GPT4Scene-qwen2vl_full_sft_mark_32_3D_img512`，infer.sh改为 `./model_outputs/${name}`。这是配置中的路径，未发现本项目从这些路径加载权重或得到评测结果的证据。

## 输入与标记来源

1. `fetch_sample.py` 从作者公开预处理ZIP按需读取JPEG，标注来自 `data/annotation/scanqa_val.json`、`sqa3d_val.json`；`selected_images_mark_3D_val_32.json` 提供143个场景的1张BEV和32张帧路径。图像目录名包含64imgs，不代表本地每场景用了64帧。
2. 单样例与paired10：从32帧列表均匀取8帧，保持长宽比缩入256×256格，4列2行并加22像素帧号栏，整体1024×556。BEV长边缩至768。A仅拼图，B在相同拼图上增加一张BEV及必要文字说明。
3. count_diagnostic12：同样8帧，比较256格与512格，分别1024×556及2048×1068；direct/evidence均不输入BEV。
4. object_verify15：每次一张1296×968原始标记帧；12次指定ID核验、3次无指定ID扫描。不输入BEV，不产生新的场景总计数。
5. keyframe20及evidence_integration20：每场景8张原始标记JPEG，A输入256格拼图。keyframe B重看同拼图，C在同拼图上追加A选择的1–2张1296×968完整原图。evidence的C/D使用相同A上下文、拼图与原图。没有增加新视角，没有BEV。原始帧和BEV都是作者已画物体编号的JPEG；本地只新增Frame栏，不运行实例分割或重画物体ID。

标记证据：上游 `evaluate/configs/eval_configs.py` 使用 `segmentor="mask3d"` 和预测实例属性；既存 `results/protocol_revision_v2/metadata_findings.txt` 记录论文采用实例mask投影的2D包围框中心放标号。因此现有来源指向 **Mask3D预测实例**，不能称为GT实例分割。对应属性文件已取得，但缺少实际JPEG标记渲染代码、逐像素mask与投影对应链；本地每个JPEG数字与预测实例的精确映射仍为**未知/未验证**。编号靠近物体不证明绑定。GT参考答案仅供评分，未送入实际推理请求。

## Prompt与生成参数

完整原文见 [00_prompt_templates.md](00_prompt_templates.md)，含单样例构造函数、direct/evidence、对象核验/扫描、初答/复核和全局整合全部模板。冻结plan记录和逐请求ledger是各轮实际设置的依据。没有把服务省略参数猜成默认0或1。

| 实验 | API模型 | temperature | top_p | max_tokens | enable_thinking | 调用策略 |
| --- | --- | --- | --- | --- | --- | --- |
| paired10 | qwen3-vl-plus | 未知（请求省略） | 未知（请求省略） | 256 | False | 1/单元，无自动重试 |
| count_diagnostic12 | qwen3-vl-plus | 0 | 未知（请求省略） | 4096 | False | 1/单元，无自动重试 |
| object_verify15 | qwen3-vl-plus | 0 | 未知（请求省略） | 4096 | False | 1/单元，无自动重试 |
| keyframe20 | qwen3-vl-plus | 0 | 1 | 256 | False | 1/单元，无自动重试 |
| evidence_integration20 | qwen3-vl-plus | 0 | 1 | 256 | False | 1/单元，无自动重试 |

所有seed均未记录/请求未指定。服务温度0仍不证明完全确定性。API参数名是max_tokens；上游本地Qwen2-VL生成函数另用max_new_tokens=128，其temperature/top_p未显式设置，实际默认值未知。

检索：未启用语义检索/RAG。图像按需下载和从固定8帧中选图不是RAG。模型代码执行：未启用。Python在外部做解析、去重、评分及离线规则回放，不是VLM主动调用代码执行工具。Few-shot：未提供示例。BEV仅见最早单样例与paired10的B。没有证据表明协议修订中的预测类别旁车或人工草稿进入付费推理输入。

## 评测入口与评分

- 数据到请求：`run.prepare/select_frames` 读本地标注和图像清单，`run.make_request` 组织文本/图像；`paired_experiment.freeze`固定10题；`keyframe_assets.choose_cases/choose_frames`和`evidence_integration_assets.choose_cases`按固定SHA256顺序选新场景的How many题。
- API：`run.infer`、`count_diagnostic.send_cell`、`keyframe_experiment.execute_cell`和`evidence_integration_experiment.execute`发HTTPS请求，保存原始回答、usage、延迟、状态和请求ID。没有在本次审计运行这些函数。
- 早期EM：`run.parse_response`提取message.content；`normalize_answer`做NFKC、casefold、边缘标点、空白、开头冠词、0–20数字词规范化，`score_answer`要求规范化预测与任一规范化参考完全相等。不是作者全部官方指标。
- 计数诊断：`parse_direct`接受非负整数或0–20英语数字词，UNKNOWN为未决。`aggregate_evidence`严格解析JSON，按可读ID合并记录，只有无关键冲突且模型声称覆盖完整才给resolved_total；confirmed_count不当作总数。六条枚举均因帧号格式在冻结主解析中失败，事后兼容Frame前缀单列，不改旧分。
- keyframe：`parse_output`要求完整JSON，A含answer/selected_frame_ids/check，B/C含answer/note；整数或UNKNOWN。`keyframe_analysis._score_record/analyze`仍用旧EM，全部20题为分母，失败/阻塞/UNKNOWN计0。
- 新计数评分：`count_scoring_v2.parse_reference_count/reference_counts/parse_answer/score_count`只提取参考中一个明确非负数量（允许带名词），匹配任一可解析参考数量；不猜复数，不裁决冲突。UNKNOWN、无效输出、失败与完全不可解析参考保留在主分母并计0。`evidence_integration_analysis.analyse`评分。D的字段/声明审计不替代答案、不回退A；字段通过不等于视觉正确。
- 对象核验：`parse_verification/parse_inventory`查字段一致性，`binding_verdict/eligibility`给保留/排除/未决。参照是两份助手盲核，不是人工真值；schema通过率不是视觉准确率。

## 已评测任务与上游支持能力

本地实际仅有 **ScanQA val子集问答/计数**及其自建对象观察诊断。SQA3D val标注已下载但没有真实预测记录；ScanRefer、Multi3DRefer、Scan2Cap没有本项目运行结果。

上游 `evaluate/val_dataset.py:ValDataset/create_dataset` 和 `calculate_scores.py:calculate_scores_for_all_tags` 支持5项任务。ScanQA支持EM1/EM1_refined与BLEU-1..4/METEOR/ROUGE-L/CIDEr，SQA3D支持整体及type分组EM，ScanRefer是IoU0.25/0.50 Acc，Multi3DRefer用匈牙利匹配后的F1@0.25/0.50（不是单目标Acc），Scan2Cap按IoU阈值算caption指标。本地没有执行上游全套评分。

## 关键文件与函数索引

| 关键文件及行号（相对实验根目录） | 函数 |
| --- | --- |
| `run.py:80` | `normalize_answer` |
| `run.py:92` | `score_answer` |
| `run.py:100` | `select_frames` |
| `run.py:117` | `prepare` |
| `run.py:175` | `make_request` |
| `run.py:200` | `parse_response` |
| `run.py:214` | `infer` |
| `fetch_sample.py:242` | `select_paths` |
| `paired_experiment.py:63` | `freeze` |
| `paired_experiment.py:164` | `execute_cell` |
| `count_diagnostic.py:43` | `make_payload` |
| `count_diagnostic.py:68` | `parse_direct` |
| `count_diagnostic.py:77` | `aggregate_evidence` |
| `count_diagnostic.py:172` | `supplemental_frame_labels` |
| `count_diagnostic.py:249` | `freeze` |
| `count_diagnostic.py:325` | `send_cell` |
| `object_verify.py:74` | `payload_for` |
| `object_verify.py:218` | `parse_verification` |
| `object_verify.py:244` | `parse_inventory` |
| `object_verify.py:262` | `binding_verdict` |
| `object_verify.py:270` | `eligibility` |
| `keyframe_assets.py:83` | `choose_cases` |
| `keyframe_assets.py:107` | `choose_frames` |
| `keyframe_assets.py:152` | `montage` |
| `keyframe_experiment.py:99` | `parse_output` |
| `keyframe_experiment.py:141` | `build_request` |
| `keyframe_experiment.py:296` | `execute_cell` |
| `keyframe_experiment.py:367` | `execute` |
| `keyframe_analysis.py:134` | `record_cost` |
| `keyframe_analysis.py:200` | `_score_record` |
| `keyframe_analysis.py:234` | `analyze` |
| `keyframe_analysis.py:350` | `score_experiment` |
| `evidence_integration_assets.py:29` | `choose_cases` |
| `evidence_integration_experiment.py:41` | `request_for` |
| `evidence_integration_experiment.py:61` | `freeze` |
| `evidence_integration_experiment.py:228` | `execute` |
| `evidence_integration_analysis.py:40` | `scored_record` |
| `evidence_integration_analysis.py:63` | `analyse` |
| `evidence_integration_analysis.py:162` | `score` |
| `count_scoring_v2.py:80` | `parse_reference_count` |
| `count_scoring_v2.py:136` | `reference_counts` |
| `count_scoring_v2.py:158` | `parse_answer` |
| `count_scoring_v2.py:177` | `score_count` |
| `integration_protocol.py:97` | `audit_review` |
| `modification_acceptance.py:166` | `evaluate` |
| `modification_acceptance.py:250` | `replay` |

## 可追溯范围

根项目git分支main没有commit，无法通过git log复原本地实验改动。上游克隆只保留commit `988e7f3`（Update README），不可据此为本地实验推定代码版本；各轮plan、implementation_manifest和ledger中存在源码及输入哈希。当前源码不一定等于历史调用时源码，审计以冻结文件和实际输出为准。私有.env未读取或复制。

## 附录：Prompt原文与拼接方式

不含密钥或base64图像；变量占位保持原样。以下为实际调用路径的模板，不执行这些代码。

### 单样例与paired10

当前 `run.py:make_request` 原文：
```python
def make_request(case, prepared, provider, model, condition, max_tokens):
    images = [prepared["api_images"]["frames"]["path"]]
    description = "The first image is a grid of local views of one indoor scene."
    if condition == "frames_bev":
        images.append(prepared["api_images"]["bev"]["path"])
        description += " The second image is the top-down BEV of the same scene. Object IDs refer to the same objects across views and BEV."
    else:
        description += " Object IDs refer to the same objects across local views."
    prompt = description + " Answer the question with only a short English word or phrase. Do not answer using an object ID.\nQuestion: " + case["prompt"]
    if provider == "gemini":
        parts = [{"text": prompt}] + [{"inlineData": {"mimeType": "image/jpeg", "data": image_base64(p)}} for p in images]
        payload = {"contents": [{"role": "user", "parts": parts}],
                   "generationConfig": {"maxOutputTokens": max_tokens}}
    else:
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_base64(p)}} for p in images]
        payload = {"model": model, "messages": [{"role": "user", "content": content}]}
        if provider == "qwen":
            payload.update(max_tokens=max_tokens, enable_thinking=False)
        else:
            payload["max_completion_tokens"] = max_tokens
    # Only images, question, and fixed instructions enter the request. No GT fields.
    return payload, images
```

### count_diagnostic.py / BASE

```text
The image is a grid of eight marked local views of ONE indoor scene. Each cell is labeled Frame followed by a frame number. The red object IDs refer to the same physical objects across views; IDs are labels, not counts. Use only visible evidence in these views, do not infer unseen objects or guess unreadable IDs. If the target, direction, or coverage cannot be established, preserve that uncertainty.

```

### count_diagnostic.py / DIRECT

```text
Return only a single nonnegative integer giving the number of distinct objects satisfying the question, or UNKNOWN if a complete count is not supported. Do not give object IDs or explanations.
```

### count_diagnostic.py / EVIDENCE

```text
Return only a JSON object in this exact schema, with no final count:
{"scope":{"anchor_id":null,"reference_frame_id":null,"interpretation":"brief visible target/range/left-right reference","ambiguous":false},
 "observations":[{"object_id":null,"frame_id":"frame number","category":"chair","in_scope":"yes","evidence":"brief directly visible evidence for category and membership","unresolved":[]}],
 "coverage":{"complete":false,"unresolved":["specific remaining issue"]}}
Inspect all eight views. Each observation must describe ONE physical object in ONE frame. Include every visible plausible chair candidate, including excluded or uncertain candidates; do not merge observations across frames yourself. Use only IDs actually readable at that object in that frame, as digit strings; use null if unreadable or ambiguous. frame_id must be one of the provided frame labels. category must be chair, not_chair, or uncertain. in_scope must be yes, no, or uncertain, and must address the question's color/location/target-table restrictions if present. Provide concise visible evidence, not hidden reasoning. unresolved is an array of specific uncertainties; use [] only when none.
For scope, anchor_id is the readable ID of the target table if applicable, otherwise null; reference_frame_id is a provided frame label only if it is needed to define a direction, otherwise null. State the chosen spatial interpretation and set ambiguous=true if another plausible target or reference changes membership. For coverage, complete=true means you claim these views support a complete count of the requested objects; otherwise false and list the limitation. Do not claim complete just because you enumerated everything you noticed. Do not create observations to reach any assumed count. Python will merge observations by readable ID and count only clear, consistent included objects.
```

### object_verify.py / BASE

```text
Inspect the supplied full original marked frame. Red numbers are projected object identifiers, not counts. A readable number near or on an object does NOT by itself prove that the number belongs to that object: projection, clutter and occlusion can make association ambiguous. Use the entire image, object boundaries, shape and spatial context. Do not assume any candidate's class. Describe only short visible evidence, not a reasoning transcript. The question below defines the target class and scope; do NOT answer it with a count. No previous answers or reference counts are supplied.
Question: {question}
Class vocabulary: chair = visually supported chair; not_chair = visually supported other class; uncertain = insufficient visible support. A sofa is not a chair. Scope must independently address the question's color, anchor table and direction, where applicable. Do not silently choose a table or viewpoint if alternatives could change membership.
Uncertainties must use one of: concrete_count_relevant (specific visible candidate/association/occlusion/anchor/direction issue that could change membership), irrelevant_to_scope (uncertainty demonstrably outside the requested scope), unsupported_offscreen (generic possibility of unseen objects, without a concrete visual indication). Briefly specify the evidence. Do not invent offscreen candidates. [] means no uncertainty. These single frames do not establish full-scene completeness.
Return only JSON; no Markdown or final count.

```

### object_verify.py / VERIFY

```text
Target ID: {target_id}. Independently check these stages in order: (1) is this exact ID readable in this frame? (2) can it be reliably associated with one physical object? (3) what class does that object's visible structure support? (4) does it satisfy the question's scope?
Use exactly this schema:
{{"id_visibility":"visible|absent|unclear","association":"clear|ambiguous|unestablished","category_label":"free object class or unknown","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","evidence":{{"id":"brief visible evidence","association":"brief visible evidence beyond number proximity","category":"brief visual evidence","scope":"brief scope evidence"}},"uncertainties":[{{"kind":"one allowed kind","detail":"specific short issue"}}]}}
If the ID is absent, use association=unestablished, category=uncertain, category_label=unknown, scope=uncertain. If ID/object association cannot be established, preserve ambiguity instead of assigning a confident ID-specific class from a nearby object. scope=yes requires a clear readable association and category=chair.

```

### object_verify.py / INVENTORY

```text
Scan the ENTIRE frame for all visible plausible chair candidates, including partial, occluded and excluded candidates. No target ID or prior candidate list is provided. Give one record per physical object in this frame. Inspect image edges and occluded seating; do not invent unseen objects or merge different objects merely because IDs seem similar. If an ID is unreadable, use null. If a readable ID cannot be reliably bound to a candidate, use null and describe the ambiguity. Include uncertain candidates with uncertainty instead of omitting them. Provide no count or coverage guarantee.
Use exactly this schema:
{"candidates":[{"object_id":"digits or null","association":"clear|ambiguous|unestablished","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","location":"brief position/appearance to identify this physical candidate","evidence":"brief visible structural and scope evidence","uncertainties":[{"kind":"one allowed kind","detail":"specific short issue"}]}]}

```

### keyframe_experiment.py / INITIAL_INSTRUCTION

```text
You are answering a counting question about ONE indoor scene.
The image is an eight-frame montage; each panel is labelled with its original frame ID.
Object numbers are auxiliary cues, not counts. Avoid counting one physical object twice.
Give your best initial count from the visible evidence. Use UNKNOWN if you cannot answer.
Select exactly ONE or TWO DISTINCT frame IDs from the allowed list whose original-resolution
images would be most useful to check a concrete uncertainty. Select frames even if confident.
Return exactly one JSON object, no prose or markdown:
{"answer":"a nonnegative integer, or UNKNOWN","selected_frame_ids":["an allowed frame ID"],"check":"one short concrete issue to inspect"}.
Do not output a chain of thought. The check field is a short inspection target only.
```

### keyframe_experiment.py / REVIEW_INSTRUCTION

```text
Review a previous answer to a counting question about ONE indoor scene.
The first image is the same eight-frame montage used for the initial answer.
If any additional images are supplied, each is a clearer original of its labelled montage
frame, NOT a new viewpoint. Use all supplied visual evidence. Object numbers are auxiliary
cues, not counts. Do not count one physical object twice. Check the stated inspection target.
The previous answer is a hypothesis: keep it if supported, change it if the evidence warrants
it, and use UNKNOWN if the count cannot be determined. Do not presume that a change helps.
Return exactly one JSON object, no prose or markdown:
{"answer":"a nonnegative integer, or UNKNOWN","note":"one short observation supporting the final answer or uncertainty"}.
Do not output a chain of thought.
```

### integration_protocol.py / INTEGRATION_INSTRUCTION

```text
Review a counting answer about ONE indoor scene.
The first image is the original eight-frame montage. Extra images are clearer
originals of labelled montage frames, NOT new viewpoints. Reconcile ALL views.
State the count unit, reference object (anchor), and scope. The previous answer
AND its interpretation are hypotheses; revise either when evidence supports it.
An object missing or cropped in ONE clearer frame is NOT evidence to remove it
from the global count. Before decreasing, compare at least TWO montage frames
and explain duplication, wrong category, wrong relation, or corrected scope.
Decreases remain allowed. Object numbers are optional cues, not ground truth.
Check the inspection target. Keep or change the answer on evidence, or UNKNOWN.
Return ONLY compact JSON with these exact fields:
{"answer":"N or UNKNOWN","unit":"short phrase","anchor":"short phrase or none",
"scope":"short phrase","changed":false,"changes":[],"global_frames":["frame ID"],
"global_note":"short observation across views"}.
changed means final answer differs from previous answer. If changing, include
1-3 changes: {"op":"add|exclude|merge|reinterpret","subject":"short phrase",
"reason":"new_visible|duplicate|category_mismatch|relation_mismatch|scope_correction|partial_visibility|not_seen|uncertain",
"frames":["allowed frame IDs"],"evidence":"short visible observation"}.
Use allowed frame IDs only. For a decrease, cite at least TWO frames in
global_frames AND in a supported removal change. Unchanged answers may use
changes:[]; global_frames must still cite at least one reviewed frame.
Keep every phrase under 8 words and the entire JSON brief. No chain of thought;
report short observations only, not a step-by-step reasoning trace.
```

### 动态字段

count_diagnostic 的拼接顺序是 BASE + Available frame labels + Question + DIRECT/EVIDENCE。对象核验用 BASE.format(question=...) 后接 VERIFY.format(target_id=...) 或 INVENTORY。keyframe 初答/复核在模板后接 Allowed frame IDs、Question，复核另接 Previous answer and inspection target (data) JSON。C额外图像前插入 Original Frame {frame_id} 文本。D保留同样动态上下文和图像，仅替换复核模板。实际逐请求文本可在keyframe/evidence的ledger.json中逐条找到，不以聊天界面文本重建。
