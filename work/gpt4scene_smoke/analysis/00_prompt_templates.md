# Prompt 原文与拼接方式

不含密钥或base64图像；变量占位保持原样。以下为实际调用路径的模板，不执行这些代码。

## 单样例与paired10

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

## count_diagnostic.py / BASE

```text
The image is a grid of eight marked local views of ONE indoor scene. Each cell is labeled Frame followed by a frame number. The red object IDs refer to the same physical objects across views; IDs are labels, not counts. Use only visible evidence in these views, do not infer unseen objects or guess unreadable IDs. If the target, direction, or coverage cannot be established, preserve that uncertainty.

```

## count_diagnostic.py / DIRECT

```text
Return only a single nonnegative integer giving the number of distinct objects satisfying the question, or UNKNOWN if a complete count is not supported. Do not give object IDs or explanations.
```

## count_diagnostic.py / EVIDENCE

```text
Return only a JSON object in this exact schema, with no final count:
{"scope":{"anchor_id":null,"reference_frame_id":null,"interpretation":"brief visible target/range/left-right reference","ambiguous":false},
 "observations":[{"object_id":null,"frame_id":"frame number","category":"chair","in_scope":"yes","evidence":"brief directly visible evidence for category and membership","unresolved":[]}],
 "coverage":{"complete":false,"unresolved":["specific remaining issue"]}}
Inspect all eight views. Each observation must describe ONE physical object in ONE frame. Include every visible plausible chair candidate, including excluded or uncertain candidates; do not merge observations across frames yourself. Use only IDs actually readable at that object in that frame, as digit strings; use null if unreadable or ambiguous. frame_id must be one of the provided frame labels. category must be chair, not_chair, or uncertain. in_scope must be yes, no, or uncertain, and must address the question's color/location/target-table restrictions if present. Provide concise visible evidence, not hidden reasoning. unresolved is an array of specific uncertainties; use [] only when none.
For scope, anchor_id is the readable ID of the target table if applicable, otherwise null; reference_frame_id is a provided frame label only if it is needed to define a direction, otherwise null. State the chosen spatial interpretation and set ambiguous=true if another plausible target or reference changes membership. For coverage, complete=true means you claim these views support a complete count of the requested objects; otherwise false and list the limitation. Do not claim complete just because you enumerated everything you noticed. Do not create observations to reach any assumed count. Python will merge observations by readable ID and count only clear, consistent included objects.
```

## object_verify.py / BASE

```text
Inspect the supplied full original marked frame. Red numbers are projected object identifiers, not counts. A readable number near or on an object does NOT by itself prove that the number belongs to that object: projection, clutter and occlusion can make association ambiguous. Use the entire image, object boundaries, shape and spatial context. Do not assume any candidate's class. Describe only short visible evidence, not a reasoning transcript. The question below defines the target class and scope; do NOT answer it with a count. No previous answers or reference counts are supplied.
Question: {question}
Class vocabulary: chair = visually supported chair; not_chair = visually supported other class; uncertain = insufficient visible support. A sofa is not a chair. Scope must independently address the question's color, anchor table and direction, where applicable. Do not silently choose a table or viewpoint if alternatives could change membership.
Uncertainties must use one of: concrete_count_relevant (specific visible candidate/association/occlusion/anchor/direction issue that could change membership), irrelevant_to_scope (uncertainty demonstrably outside the requested scope), unsupported_offscreen (generic possibility of unseen objects, without a concrete visual indication). Briefly specify the evidence. Do not invent offscreen candidates. [] means no uncertainty. These single frames do not establish full-scene completeness.
Return only JSON; no Markdown or final count.

```

## object_verify.py / VERIFY

```text
Target ID: {target_id}. Independently check these stages in order: (1) is this exact ID readable in this frame? (2) can it be reliably associated with one physical object? (3) what class does that object's visible structure support? (4) does it satisfy the question's scope?
Use exactly this schema:
{{"id_visibility":"visible|absent|unclear","association":"clear|ambiguous|unestablished","category_label":"free object class or unknown","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","evidence":{{"id":"brief visible evidence","association":"brief visible evidence beyond number proximity","category":"brief visual evidence","scope":"brief scope evidence"}},"uncertainties":[{{"kind":"one allowed kind","detail":"specific short issue"}}]}}
If the ID is absent, use association=unestablished, category=uncertain, category_label=unknown, scope=uncertain. If ID/object association cannot be established, preserve ambiguity instead of assigning a confident ID-specific class from a nearby object. scope=yes requires a clear readable association and category=chair.

```

## object_verify.py / INVENTORY

```text
Scan the ENTIRE frame for all visible plausible chair candidates, including partial, occluded and excluded candidates. No target ID or prior candidate list is provided. Give one record per physical object in this frame. Inspect image edges and occluded seating; do not invent unseen objects or merge different objects merely because IDs seem similar. If an ID is unreadable, use null. If a readable ID cannot be reliably bound to a candidate, use null and describe the ambiguity. Include uncertain candidates with uncertainty instead of omitting them. Provide no count or coverage guarantee.
Use exactly this schema:
{"candidates":[{"object_id":"digits or null","association":"clear|ambiguous|unestablished","category":"chair|not_chair|uncertain","scope":"yes|no|uncertain","location":"brief position/appearance to identify this physical candidate","evidence":"brief visible structural and scope evidence","uncertainties":[{"kind":"one allowed kind","detail":"specific short issue"}]}]}

```

## keyframe_experiment.py / INITIAL_INSTRUCTION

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

## keyframe_experiment.py / REVIEW_INSTRUCTION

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

## integration_protocol.py / INTEGRATION_INSTRUCTION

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

## 动态字段

count_diagnostic 的拼接顺序是 BASE + Available frame labels + Question + DIRECT/EVIDENCE。对象核验用 BASE.format(question=...) 后接 VERIFY.format(target_id=...) 或 INVENTORY。keyframe 初答/复核在模板后接 Allowed frame IDs、Question，复核另接 Previous answer and inspection target (data) JSON。C额外图像前插入 Original Frame {frame_id} 文本。D保留同样动态上下文和图像，仅替换复核模板。实际逐请求文本可在keyframe/evidence的ledger.json中逐条找到，不以聊天界面文本重建。
