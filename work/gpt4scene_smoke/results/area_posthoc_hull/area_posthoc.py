"""Post-hoc control for the room-size rule of router v1: the calibrated hull on its own.

Router v1 answers a room-size question with sqrt(t * c * p): t is the area of the convex
hull of the Mask3D box footprints, p is the model's frames-only answer and c is a
development-set correction for the model. The development screening compared the model,
the corrected model, both fusions and the raw hull, but never gave the hull the same
correction. This script does that with the project's own fitting function on the same 14
development questions, then scores the two held-out sets next to the archived router
answers of all four models.

It reads archived files only, checks their digests, makes no model calls and was written
after every confirmatory result had been published. Without arguments it checks that the
committed results reproduce; --out DIR writes the JSON, the report and the digests to DIR.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent
sys.path.insert(0, str(RESULTS.parent))
import offline_fusion_v1 as fusion  # noqa: E402  the router's own coefficient fit
import vsi_v1_scoring as scoring  # noqa: E402  verbatim official VSI-Bench MRA
from vsi_v1_analysis import holm, inference  # noqa: E402  same helpers as the router analysis
from vsi_metric_confirm_v2_analysis import fixed_effect  # noqa: E402

TASK = "room_size_estimation"
MODELS = ("q3", "q36", "Kimi", "GPT-4o")
GROUPS = (1, 2)
NAME = "POSTHOC_AREA"
SOURCES = {
    "offline_fusion_v1/per_question_results.json": "8a91e5d445f712da87ddcb82ced15ad7402870aa0893ed88ca56a6eee3a06b44",
    "routed_confirm_v1/selection.json": "b0e3208d67a207a4380bef163ccfd77fe53aa1fb69d5418c8eb001100737a420",
    "routed_confirm_v1/predictions.json": "45cf25d9fd0b066f7bbc86d9766700898cf1b0e31a48248ebf8b87e71ce5fe9a",
    "routed_confirm_v1/per_question.json": "6b7c58a06e6afefb394d9d41a49892d9a382c7693c629f6560dc93cd19f4e768",
    "routed_confirm_q3_v1/predictions.json": "f9ebda948a255a70d6239fd23cd5380590dd6e05c50d0e2396e5af91ab0a8b1c",
    "routed_confirm_q3_v1/per_question.json": "4a9ee5ad7eb44c6d4cbb73f6f53a20948a1cfcf2e10703de2542e7f6cc42be57",
    "routed_confirm_kimi_v1/amended/predictions.json": "fd47450fe78e74720c5f5a9abd6c8882d20ca9c618ff3ae2aeebe4e0597b8d22",
    "routed_confirm_kimi_v1/amended/per_question.json": "f9257cfab9ed4584addb9e16d36ec78853be119a9a68fc72e762930262f2c678",
    "gpt4o_vsi_v1/predictions_A.json": "127cf6c32197d5850539d54453941c2d8007cedf2085e7002f0fb73806100fb7",
    "gpt4o_vsi_v1/scores_A.json": "842a0cc644ef962f2835b7b099132ecb62a4765a0152ac72edfd2e05346eff54",
}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(name):
    path = RESULTS / name
    if sha256(path) != SOURCES[name]:
        raise ValueError(f"Source digest differs: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def number(answer):
    """The official parse of a numeric answer; None when the official scorer would give 0."""
    if answer is None:
        return None
    value = scoring.to_float(scoring.fuzzy_matching(str(answer)))
    return value if value is not None and math.isfinite(value) else None


def mra(answer, target):
    """Official VSI-Bench MRA, with its worst case (0) for answers it cannot parse."""
    try:
        return float(scoring.mean_relative_accuracy(
            scoring.to_float(scoring.fuzzy_matching(str(answer))), scoring.to_float(str(target)), .5, .95, .05))
    except TypeError:
        return 0.0


def coefficient(rows):
    """c = exp(-median(log x - log y)) via offline_fusion_v1.fit_coefficient."""
    return fusion.fit_coefficient([dict(qid=r["qid"], prediction=r["estimate"], target=r["reference"])
                                   for r in rows])["coefficient"]


def loso(rows):
    """Corrected estimates with the coefficient fitted on the other scenes only."""
    return {r["qid"]: coefficient([x for x in rows if x["scene"] != r["scene"]]) * r["estimate"] for r in rows}


def development():
    hull, archived, raw = {}, {}, {}
    for r in load("offline_fusion_v1/per_question_results.json"):
        if r["question_type"] != TASK:
            continue
        item = dict(qid=r["qid"], scene=r["scene_id"], estimate=float(r["methods"]["B2"]["tool"]),
                    reference=float(r["ground_truth"]))
        if hull.setdefault(r["qid"], item) != item:
            raise ValueError("Development hull differs between models")
        model = r["model"].split("_")[0]
        archived.setdefault(model, {})[r["qid"]] = dict(
            model=r["baseline_mra"], **{m: r["methods"][m]["score"] for m in ("A", "B1", "B2")})
        raw.setdefault(model, {})[r["qid"]] = (r["baseline_numeric"], float(r["methods"]["A"]["answer"]))
    return sorted(hull.values(), key=lambda r: r["qid"]), archived, raw


def answers():
    """Archived frames-only and router answers with their traces, for every model and question."""
    out = {}

    def add(model, qid, group, scene, outputs, trace):
        out[(model, qid)] = dict(group=group, scene=scene, R=outputs["R"], route=outputs["route"],
                                 tool=trace.get("tool"), reason=trace.get("reason"),
                                 model_value=trace.get("model_value"))

    for model, name in (("q3", "routed_confirm_q3_v1"), ("q36", "routed_confirm_v1")):
        for r in load(f"{name}/predictions.json"):
            if r["task"] == TASK:
                add(model, r["qid"], r["group"], r["scene"], r["answers"], r["route_trace"])
    for r in load("routed_confirm_kimi_v1/amended/predictions.json"):
        if r["question_type"] == TASK:
            add("Kimi", r["qid"], r["group"], r["scene_id"], r["outputs"]["primary"], r["traces"]["primary"])
    for r in load("gpt4o_vsi_v1/predictions_A.json")["predictions"]:
        if r["question_type"] == TASK and r.get("group") in GROUPS:
            add("GPT-4o", r["qid"], r["group"], r["scene_id"], r["outputs"]["numeric"], r["traces"]["numeric"])
    return out


def archived_scores():
    out = {}
    for model, name in (("q3", "routed_confirm_q3_v1"), ("q36", "routed_confirm_v1")):
        for r in load(f"{name}/per_question.json"):
            if r["task"] == TASK:
                out[(model, r["qid"])] = r["scores"]
    for r in load("routed_confirm_kimi_v1/amended/per_question.json")["primary"]:
        if r["question_type"] == TASK:
            out[("Kimi", r["qid"])] = r["scores"]
    for r in load("gpt4o_vsi_v1/scores_A.json")["by_parser"]["numeric"]["per_question"]:
        if r["question_type"] == TASK:
            out[("GPT-4o", r["qid"])] = r["scores"]
    return out


def default_reference():
    return os.environ.get("VSI_BENCH_DEBIASED") or load("routed_confirm_v1/selection.json")["reference_path"]


def references(qids, path):
    import pyarrow.parquet as pq
    selection = load("routed_confirm_v1/selection.json")
    path = Path(path or default_reference())
    if sha256(path) != selection["reference_sha256"]:
        raise ValueError("Reference table differs from routed_confirm_v1/selection.json")
    rows = pq.read_table(path, columns=["id", "dataset", "scene_name", "question_type", "ground_truth"],
                         filters=[("id", "in", sorted(qids)), ("dataset", "==", "scannet")]).to_pylist()
    by_id = {r["id"]: r for r in rows}
    if set(by_id) != set(qids) or len(rows) != len(qids):
        raise ValueError("Reference scope mismatch")
    return by_id, path.name, selection["reference_sha256"]


def median_ratio(pairs):
    return float(np.median([x / y for x, y in pairs]))


def log_sd(pairs):
    return float(np.std([math.log(x / y) for x, y in pairs], ddof=1))


def compare(rows, model, key="calibrated_hull"):
    deltas = [r["scores"][key] - r["models"][model]["scores"]["router"] for r in rows]
    stats = inference(deltas, [r["scene"] for r in rows], permutations=True)
    return dict(n=stats["n"], difference=stats["difference"], ci95=stats["ci95"], scene_ci95=stats["scene_ci95"],
                p=stats["p"], better=sum(d > 0 for d in deltas), worse=sum(d < 0 for d in deltas),
                tie=sum(d == 0 for d in deltas)), deltas


def analyze(reference_path=None):
    dev_rows, dev_archived, dev_raw = development()
    c = coefficient(dev_rows)
    dev_loso = loso(dev_rows)
    found, archive = answers(), archived_scores()
    qids = sorted({q for _, q in found})
    if set(found) != {(m, q) for m in MODELS for q in qids} or set(archive) != set(found):
        raise ValueError("Models do not share the same held-out questions")
    meta = {}
    for (model, q), a in sorted(found.items()):
        m = meta.setdefault(q, dict(group=a["group"], scene=a["scene"], hull=None))
        if (m["group"], m["scene"]) != (a["group"], a["scene"]):
            raise ValueError(f"Question identity differs between models: {q}")
        if a["tool"] is not None:
            if m["hull"] is None:
                m["hull"] = float(a["tool"])
            elif m["hull"] != float(a["tool"]):
                raise ValueError(f"Hull differs between models: {q}")
    if any(m["hull"] is None for m in meta.values()):
        raise ValueError("A held-out question has no hull value")
    refs, reference_name, reference_sha = references(qids, reference_path)
    for q in qids:
        if (refs[q]["scene_name"], refs[q]["question_type"]) != (meta[q]["scene"], TASK):
            raise ValueError(f"Reference identity mismatch: {q}")
    target = {q: float(refs[q]["ground_truth"]) for q in qids}

    checked = 0
    for (model, q), a in found.items():
        for arm in ("R", "route"):
            if abs(mra(a[arm], target[q]) - archive[(model, q)][arm]) > 1e-12:
                raise ValueError(f"Rescoring differs from the archive: {model} {q} {arm}")
            checked += 1

    per_question = []
    for q in qids:
        t, y = meta[q]["hull"], target[q]
        record = dict(qid=q, group=meta[q]["group"], scene=meta[q]["scene"], reference=y, hull=t,
                      calibrated_hull=c * t, scores=dict(hull=mra(t, y), calibrated_hull=mra(c * t, y)), models={})
        for model in MODELS:
            a = found[(model, q)]
            routed = number(a["route"])
            fused = math.sqrt(c) * routed if routed is not None and a["reason"] == "geometric_fusion" else routed
            record["models"][model] = dict(
                image_only=a["R"], router=a["route"], router_reason=a["reason"], calibrated_model=a["model_value"],
                scores=dict(image_only=mra(a["R"], y), router=mra(a["route"], y), calibrated_fusion=mra(fused, y)))
        per_question.append(record)

    dev = dict(n=len(dev_rows), coefficient=c,
               hull_above_reference=sum(r["estimate"] > r["reference"] for r in dev_rows),
               hull_median_ratio=median_ratio([(r["estimate"], r["reference"]) for r in dev_rows]),
               hull_log_sd=log_sd([(r["estimate"], r["reference"]) for r in dev_rows]),
               mra=dict(hull=float(np.mean([mra(r["estimate"], r["reference"]) for r in dev_rows])),
                        calibrated_hull_loso=float(np.mean([mra(dev_loso[r["qid"]], r["reference"]) for r in dev_rows])),
                        calibrated_hull_in_sample=float(np.mean([mra(c * r["estimate"], r["reference"]) for r in dev_rows]))),
               models={})
    references_dev = {r["qid"]: r["reference"] for r in dev_rows}
    for model, scores in sorted(dev_archived.items()):
        raw = dev_raw[model]
        valid = [(raw[q][0], references_dev[q]) for q in raw if raw[q][0] is not None and raw[q][0] > 0]
        dev["models"][model] = dict(
            mra={k: float(np.mean([s[k] for s in scores.values()])) for k in ("model", "A", "B1", "B2")},
            model_above_reference=sum(x > y for x, y in valid), answered=len(valid),
            model_median_ratio=median_ratio(valid),
            calibrated_model_log_sd=log_sd([(raw[q][1], references_dev[q]) for q in raw]))

    heldout, deltas = {}, {m: {} for m in MODELS}
    for g in GROUPS:
        rows = [r for r in per_question if r["group"] == g]
        pairs = [(r["hull"], r["reference"]) for r in rows]
        summary = dict(n=len(rows), hull_above_reference=sum(x > y for x, y in pairs),
                       hull_median_ratio=median_ratio(pairs), hull_log_sd=log_sd(pairs),
                       mra=dict(hull=float(np.mean([r["scores"]["hull"] for r in rows])),
                                calibrated_hull=float(np.mean([r["scores"]["calibrated_hull"] for r in rows]))),
                       models={})
        for model in MODELS:
            comparison, deltas[model][g] = compare(rows, model)
            raw = [(number(r["models"][model]["image_only"]), r["reference"]) for r in rows]
            raw = [(x, y) for x, y in raw if x is not None and x > 0]
            calibrated = [(r["models"][model]["calibrated_model"], r["reference"]) for r in rows
                          if r["models"][model]["calibrated_model"] is not None]
            answered = [r for r in rows if number(r["models"][model]["router"]) is not None]
            only, _ = compare(answered, model)
            summary["models"][model] = dict(
                mra={k: float(np.mean([r["models"][model]["scores"][k] for r in rows]))
                     for k in ("image_only", "router", "calibrated_fusion")},
                unanswered=len(rows) - len(answered), model_above_reference=sum(x > y for x, y in raw),
                answered=len(raw), model_median_ratio=median_ratio(raw),
                calibrated_model_log_sd=log_sd(calibrated), calibrated_hull_minus_router=comparison,
                answered_only=only if len(answered) < len(rows) else None)
        for model, p in zip(MODELS, holm([summary["models"][m]["calibrated_hull_minus_router"]["p"] for m in MODELS]),
                            strict=True):
            summary["models"][model]["calibrated_hull_minus_router"]["p_holm"] = p
        heldout[str(g)] = summary
    pooled = {m: fixed_effect([(str(g), deltas[m][g]) for g in GROUPS]) for m in MODELS}

    return dict(
        analysis="area_posthoc_hull", date="2026-11-26",
        status="post-hoc descriptive analysis; not preregistered; no model calls; archived files unchanged",
        units="MRA and differences on the 0-1 scale; reports multiply by 100",
        sources=SOURCES, reference=dict(file=reference_name, sha256=reference_sha),
        scoring=dict(function="vsi_v1_scoring.mean_relative_accuracy(start=.5, end=.95, interval=.05)",
                     official_commit=scoring.OFFICIAL_COMMIT, unparseable_answer=0.0),
        coefficient=dict(value=c, formula="exp(-median(log t - log y))", function="offline_fusion_v1.fit_coefficient",
                         fitted_on="the 14 development room-size questions of offline_fusion_v1"),
        statistics=("vsi_v1_analysis.inference: 1,000 paired bootstrap draws, 10,000 sign flips and a scene "
                    "bootstrap, seed 0; Holm across the four models within each held-out set; "
                    "vsi_metric_confirm_v2_analysis.fixed_effect across the two sets"),
        validation=dict(archived_scores_rechecked=checked, mismatches=0),
        development=dev, heldout=heldout, pooled=pooled, per_question=per_question)


# ---------------------------------------------------------------- report

def pts(x, sign=False):
    return f"{100 * x:+.2f}" if sign else f"{100 * x:.2f}"


def ci(pair):
    return f"[{100 * pair[0]:+.2f}, {100 * pair[1]:+.2f}]"


def pv(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def render(res):
    d, h, c = res["development"], res["heldout"], res["coefficient"]["value"]
    q36, q3 = d["models"]["q36"]["mra"], d["models"]["q3"]["mra"]
    lines = [
        "# 面积题事后对照：只用校准后的凸包",
        "",
        "**这是事后描述性分析，不属于任何预注册。** 2026-11-26 审阅 report 时提出，这时所有确证结果都已公布。"
        "分析只读取已归档的回答和 VSI-Bench 参考答案，没有调用模型，也没有改动任何档案文件。各实验预注册的结论不受影响。",
        "",
        "## 问题",
        "",
        "路由器 v1 回答房间面积题用的是 √(t × c × p)：t 是 Mask3D 物体框水平投影的凸包面积，p 是模型只看图给出的答案，"
        "c 是在开发集上为模型拟合的校正系数。开发阶段比较过模型原答案、只校正模型（A）、不校正直接融合（B1）、"
        "校正后融合（B2）和原始凸包，唯独没有比较“只校正凸包、不用模型”。",
        "",
        f"这里补上这个对照：用同一个函数（`offline_fusion_v1.fit_coefficient`，c = exp(−median(log t − log y))），"
        f"在同样的 {d['n']} 道开发题上为凸包拟合系数，得到 c = {c:.5f}，再直接给两批留出题打分。",
        "",
        "## 开发集",
        "",
        "校准凸包按场景留一拟合，与当时 A、B2 的做法相同。",
        "",
        "| 方法 | MRA |",
        "|---|---:|",
        f"| 原始凸包（不用模型） | {pts(d['mra']['hull'])} |",
        f"| 校准凸包（不用模型，按场景留一） | {pts(d['mra']['calibrated_hull_loso'])} |",
        f"| q36：原答案 / A / B1 / B2 | {pts(q36['model'])} / {pts(q36['A'])} / {pts(q36['B1'])} / {pts(q36['B2'])} |",
        f"| q3：原答案 / A / B1 / B2 | {pts(q3['model'])} / {pts(q3['A'])} / {pts(q3['B1'])} / {pts(q3['B2'])} |",
        "",
        f"校准凸包在开发集上就高于当时选中的 B2。也就是说，只要开发阶段放进这个对照，"
        f"不看任何留出数据也会选它。",
        "",
        "## 两批留出题",
        "",
        "| 方法 | 第一批（30 题） | 第二批（30 题） |",
        "|---|---:|---:|",
        f"| 原始凸包（不用模型） | {pts(h['1']['mra']['hull'])} | {pts(h['2']['mra']['hull'])} |",
        f"| 校准凸包（不用模型） | {pts(h['1']['mra']['calibrated_hull'])} | {pts(h['2']['mra']['calibrated_hull'])} |",
    ]
    for m in MODELS:
        a, b = h["1"]["models"][m]["mra"], h["2"]["models"][m]["mra"]
        lines.append(f"| {m}：只看图 / 路由器 | {pts(a['image_only'])} / {pts(a['router'])} | "
                     f"{pts(b['image_only'])} / {pts(b['router'])} |")
    lines += [
        "",
        "校准凸包减路由器，单位是 MRA 分。方括号是逐题配对 bootstrap 的 95% 区间；p 来自符号翻转检验，"
        "括号里是同一批四个模型之间做 Holm 校正后的值；两批合并用固定效应。",
        "",
        "| 模型 | 第一批 | p（Holm） | 第二批 | p（Holm） | 两批合并 [95% CI] |",
        "|---|---|---|---|---|---|",
    ]
    for m in MODELS:
        a = h["1"]["models"][m]["calibrated_hull_minus_router"]
        b = h["2"]["models"][m]["calibrated_hull_minus_router"]
        pool = res["pooled"][m]
        lines.append(f"| {m} | {pts(a['difference'], True)} {ci(a['ci95'])} | {pv(a['p'])}（{pv(a['p_holm'])}） | "
                     f"{pts(b['difference'], True)} {ci(b['ci95'])} | {pv(b['p'])}（{pv(b['p_holm'])}） | "
                     f"{pts(pool['estimate'], True)} {ci(pool['ci95'])} |")
    k1, k2 = h["1"]["models"]["Kimi"], h["2"]["models"]["Kimi"]
    better = sum(h[g]["models"][m]["calibrated_hull_minus_router"]["difference"] > 0 for g in ("1", "2") for m in MODELS)
    lines += [
        "",
        (f"8 个点估计全部为正。" if better == 8 else f"8 个点估计里有 {better} 个为正。") +
        f"Kimi 在第一批有 {k1['unanswered']} 道、第二批有 {k2['unanswered']} 道题"
        "没有给出可解析的答案，路由器无法融合，这些题记 0 分；只看它答了的题，差距为 "
        f"{pts(k1['answered_only']['difference'], True)} {ci(k1['answered_only']['ci95'])} 和 "
        f"{pts(k2['answered_only']['difference'], True)} {ci(k2['answered_only']['ci95'])}。",
        "",
        "## 为什么",
        "",
        f"1. **凸包偏大，而且偏得很稳定。** 凸包大于参考值的题：开发集 {d['hull_above_reference']}/{d['n']}，"
        f"第一批 {h['1']['hull_above_reference']}/{h['1']['n']}，第二批 {h['2']['hull_above_reference']}/{h['2']['n']}；"
        f"凸包与参考值之比的中位数依次为 {d['hull_median_ratio']:.3f}、{h['1']['hull_median_ratio']:.3f}、"
        f"{h['2']['hull_median_ratio']:.3f}。[VSI-Bench 论文](https://arxiv.org/abs/2412.14171)附录 B.1 写明，"
        "房间面积是用场景点云的 alpha shape 算出来的。alpha shape 贴着点云的轮廓走，凸包会把凹进去的部分也包进来，"
        "这可能是偏大的主要原因，这里没有逐题验证。",
        f"2. **模型也高估，而且误差分散得多。** 开发集上 q36、q3 原答案与参考值之比的中位数为 "
        f"{d['models']['q36']['model_median_ratio']:.3f}、{d['models']['q3']['model_median_ratio']:.3f}，"
        f"两批留出题上四个模型在 "
        f"{min(h[g]['models'][m]['model_median_ratio'] for g in ('1', '2') for m in MODELS):.3f} 到 "
        f"{max(h[g]['models'][m]['model_median_ratio'] for g in ('1', '2') for m in MODELS):.3f} 之间。"
        f"对数误差的标准差，开发集上凸包是 {d['hull_log_sd']:.3f}，校正后的 q36、q3 是 "
        f"{d['models']['q36']['calibrated_model_log_sd']:.3f}、{d['models']['q3']['calibrated_model_log_sd']:.3f}；"
        f"两批留出题上凸包是 {h['1']['hull_log_sd']:.3f}、{h['2']['hull_log_sd']:.3f}，校正后的四个模型在 "
        f"{min(h[g]['models'][m]['calibrated_model_log_sd'] for g in ('1', '2') for m in MODELS):.3f} 到 "
        f"{max(h[g]['models'][m]['calibrated_model_log_sd'] for g in ('1', '2') for m in MODELS):.3f} 之间。",
        "3. **问题在噪声，不在偏差。** 把 B2 里的凸包也先乘以 c 再融合，相当于把路由器答案乘以 √c。"
        "这样得到的 MRA 为："
        + "；".join(f"{m} {pts(h['1']['models'][m]['mra']['calibrated_fusion'])} / "
                   f"{pts(h['2']['models'][m]['mra']['calibrated_fusion'])}" for m in MODELS)
        + "。它们和原路由器差不多，仍明显低于校准凸包。几何平均给误差大得多的模型答案一半权重，拉低了精度。",
        "",
        "## 怎么理解",
        "",
        "- 预注册的结论不变：路由器 v1 在四个模型、两批留出题上都通过，面积这一项也比只看图高出很多。",
        "- 变化在于面积收益从哪里来。收益来自场景几何本身，“模型和几何融合更好”没有得到支持；"
        "“凸包偏小、模型偏大、两者相互抵消”的解释也不成立。",
        "- 以上比较都以 VSI-Bench 的参考值为准，而它和凸包来自同一份扫描。按 ReVSI 的人工复核面积重算"
        "（[area_posthoc_revsi](../area_posthoc_revsi/POSTHOC_REVSI.md)），路由器对只看图的提升依然成立，"
        "校准凸包对路由器的优势则在 q3、q36 和 GPT-4o 上缩小到区间含 0。",
        "- 局限：这是看过全部结果之后的比较；两批留出题已经用于四个模型的评估；每批只有 30 题，"
        "MRA 以 0.1 为一档，单批的区间都较宽。系数只用开发集拟合，校准凸包的留出成绩没有用到留出题的参考答案。",
        "- 如果要把面积规则改成校准凸包，需要在新的数据上重新确证。",
        "",
        "## 复现",
        "",
        "在仓库根目录运行：",
        "",
        "```bash",
        "# 检查已提交的结果能否重现，不写任何文件",
        "python3 -B work/gpt4scene_smoke/results/area_posthoc_hull/area_posthoc.py",
        "# 把 JSON、本报告和摘要写进一个新目录",
        "python3 -B work/gpt4scene_smoke/results/area_posthoc_hull/area_posthoc.py --out local_runs/area_posthoc",
        "# 计分、系数和留一拟合的测试",
        "python3 -B -m pytest work/gpt4scene_smoke/results/area_posthoc_hull",
        "```",
        "",
        "需要 numpy、pyarrow，以及本地的 VSI-Bench 参考表 `test_debiased.parquet`。参考表不进仓库，"
        "路径记在 [routed_confirm_v1/selection.json](../routed_confirm_v1/selection.json) 里，"
        "也可以用 `--reference` 或环境变量 `VSI_BENCH_DEBIASED` 指定，脚本会核对它的 SHA256。"
        f"各输入文件的 SHA256 写在脚本里。用同一个官方 MRA 函数重算四个模型的 "
        f"{res['validation']['archived_scores_rechecked']} 个归档分数，全部一致。逐题数值见 [{NAME}.json]({NAME}.json)。",
        "",
    ]
    return "\n".join(lines)


def outputs(res):
    body = json.dumps(res, ensure_ascii=False, indent=1) + "\n"
    report = render(res)
    digests = "".join(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n"
                      for name, text in ((f"{NAME}.md", report), (f"{NAME}.json", body)))
    return {f"{NAME}.json": body, f"{NAME}.md": report, f"{NAME}.sha256": digests}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", help="VSI-Bench test_debiased.parquet (default: path in selection.json)")
    parser.add_argument("--out", help="write the outputs to this new or empty directory")
    args = parser.parse_args(argv)
    files = outputs(analyze(args.reference))
    if args.out:
        out = Path(args.out)
        if out.resolve() != HERE and out.exists() and any(out.iterdir()):
            raise SystemExit(f"{out} is not empty")
        out.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (out / name).write_text(text, encoding="utf-8")
        print(f"wrote {', '.join(files)} to {out}")
        return 0
    differing = [n for n, text in files.items()
                 if not (HERE / n).exists() or (HERE / n).read_text(encoding="utf-8") != text]
    print("committed results reproduce" if not differing else f"differs from committed files: {differing}")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
