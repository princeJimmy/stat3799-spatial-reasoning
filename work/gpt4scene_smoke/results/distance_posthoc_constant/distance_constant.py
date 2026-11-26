"""Post-hoc check of what the model's own estimate contributes to the distance rule.

On questions where Mask3D yields several candidate distances, router v1 (rule C1) answers
with the candidate closest on a log scale to the model's frames-only estimate. The rule
compares numbers only; it never checks which object pair a candidate belongs to. This
script replaces the model's estimate with one constant, the median reference distance of
the 83 development distance questions, and re-scores the held-out multi-candidate
questions for all four models. The difference is what the per-question estimate adds.

Offline and descriptive: it reads archived predictions, candidate pools and the
VSI-Bench reference table, checks their digests, reproduces every archived C1 choice,
makes no model calls and changes no archived file. Without arguments it checks that the
committed results reproduce; --out DIR writes the JSON, the report and the digests to DIR.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent
sys.path.insert(0, str(RESULTS / "area_posthoc_hull"))
import area_posthoc as ap  # noqa: E402  official MRA, number parser, reference loader
import offline_fusion_v1 as fusion  # noqa: E402  the router's own C1 choice
from vsi_v1_analysis import holm, inference  # noqa: E402
from vsi_metric_confirm_v2_analysis import fixed_effect  # noqa: E402

TASK = "object_abs_distance"
MODELS = ap.MODELS
GROUPS = ap.GROUPS
NAME = "POSTHOC_DISTANCE"
SOURCES = dict(ap.SOURCES)
SOURCES["routed_confirm_v1/candidates.json"] = "83816aeaedd4a36b52d9ef0bc240240c2540733f82dbb637b89b9a5cb121f50b"


def load(name):
    path = RESULTS / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCES[name]:
        raise ValueError(f"Source digest differs: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def constant_estimate():
    dev = {r["qid"]: float(r["ground_truth"]) for r in load("offline_fusion_v1/per_question_results.json")
           if r["question_type"] == TASK}
    return float(np.median(list(dev.values()))), len(dev)


def answers():
    out = {}
    for model, name in (("q3", "routed_confirm_q3_v1"), ("q36", "routed_confirm_v1")):
        for r in load(f"{name}/predictions.json"):
            if r["task"] == TASK:
                out[(model, r["qid"])] = dict(group=r["group"], scene=r["scene"], R=r["answers"]["R"],
                                              route=r["answers"]["route"], reason=r["route_trace"].get("reason"))
    for r in load("routed_confirm_kimi_v1/amended/predictions.json"):
        if r["question_type"] == TASK:
            out[("Kimi", r["qid"])] = dict(group=r["group"], scene=r["scene_id"], R=r["outputs"]["primary"]["R"],
                                           route=r["outputs"]["primary"]["route"],
                                           reason=r["traces"]["primary"].get("reason"))
    for r in load("gpt4o_vsi_v1/predictions_A.json")["predictions"]:
        if r["question_type"] == TASK and r.get("group") in GROUPS:
            out[("GPT-4o", r["qid"])] = dict(group=r["group"], scene=r["scene_id"], R=r["outputs"]["numeric"]["R"],
                                             route=r["outputs"]["numeric"]["route"],
                                             reason=r["traces"]["numeric"].get("reason"))
    return out


def analyze(reference_path=None):
    p0, n_dev = constant_estimate()
    pools = load("routed_confirm_v1/candidates.json")
    found = answers()
    qids = sorted({q for _, q in found})
    if set(found) != {(m, q) for m in MODELS for q in qids}:
        raise ValueError("Models do not share the same distance questions")
    refs, reference_name, reference_sha = ap.references(qids, reference_path)
    target = {q: float(refs[q]["ground_truth"]) for q in qids}
    multi = [q for q in qids if pools[str(q)]["mode"] == "multiple"]

    reproduced, per_question = 0, []
    for q in multi:
        cands = pools[str(q)]["candidates"]
        const = fusion.choose_candidate(cands, p0)
        scores = [ap.mra(c["distance"], target[q]) for c in cands]
        best = max(scores)
        record = dict(qid=q, group=found[("q3", q)]["group"], scene=found[("q3", q)]["scene"], reference=target[q],
                      candidates=[c["distance"] for c in cands], constant_choice=const["distance"],
                      constant_score=ap.mra(const["distance"], target[q]), best_candidate_score=best, models={})
        for m in MODELS:
            a = found[(m, q)]
            est = ap.number(a["R"])
            mine = fusion.choose_candidate(cands, est) if est is not None else None
            if mine is not None:
                if abs(mine["distance"] - float(a["route"])) > 1e-9:
                    raise ValueError(f"Archived C1 choice not reproduced: {m} {q}")
                reproduced += 1
            record["models"][m] = dict(estimate=est, router=a["route"], router_score=ap.mra(a["route"], target[q]),
                                       frames_score=ap.mra(a["R"], target[q]),
                                       picked_best=mine is not None and ap.mra(mine["distance"], target[q]) == best)
        record["constant_picked_best"] = record["constant_score"] == best
        per_question.append(record)

    groups, deltas = {}, {m: {} for m in MODELS}
    for g in GROUPS:
        rows = [r for r in per_question if r["group"] == g]
        scenes = [r["scene"] for r in rows]
        summary = dict(n=len(rows), constant_mra=float(np.mean([r["constant_score"] for r in rows])),
                       best_candidate_mra=float(np.mean([r["best_candidate_score"] for r in rows])),
                       constant_picked_best=sum(r["constant_picked_best"] for r in rows), models={})
        for m in MODELS:
            d = [r["models"][m]["router_score"] - r["constant_score"] for r in rows]
            deltas[m][g] = d
            stats = inference(d, scenes, permutations=True)
            vs_frames = inference([r["constant_score"] - r["models"][m]["frames_score"] for r in rows], scenes)
            summary["models"][m] = dict(
                router_mra=float(np.mean([r["models"][m]["router_score"] for r in rows])),
                frames_mra=float(np.mean([r["models"][m]["frames_score"] for r in rows])),
                estimate_minus_constant=dict(difference=stats["difference"], ci95=stats["ci95"],
                                             scene_ci95=stats["scene_ci95"], p=stats["p"]),
                constant_minus_frames=dict(difference=vs_frames["difference"], ci95=vs_frames["ci95"]),
                picked_best=sum(r["models"][m]["picked_best"] for r in rows),
                unanswered=sum(r["models"][m]["estimate"] is None for r in rows))
        for m, p in zip(MODELS, holm([summary["models"][m]["estimate_minus_constant"]["p"] for m in MODELS]),
                        strict=True):
            summary["models"][m]["estimate_minus_constant"]["p_holm"] = p
        groups[str(g)] = summary
    pooled = {m: fixed_effect([(str(g), deltas[m][g]) for g in GROUPS]) for m in MODELS}
    return dict(
        analysis="distance_posthoc_constant", date="2026-11-26",
        status="post-hoc descriptive analysis; not preregistered; no model calls; archived files unchanged",
        units="MRA and differences on the 0-1 scale; reports multiply by 100",
        sources=SOURCES, reference=dict(file=reference_name, sha256=reference_sha),
        constant=dict(value=p0, definition="median reference distance of the development distance questions",
                      development_questions=n_dev),
        rule="offline_fusion_v1.choose_candidate: nearest candidate on a log scale; zero distances are skipped",
        validation=dict(archived_c1_choices_reproduced=reproduced),
        groups=groups, pooled=pooled, per_question=per_question)


# ---------------------------------------------------------------- report

def pts(x, sign=False):
    return f"{100 * x:+.2f}" if sign else f"{100 * x:.2f}"


def ci(pair):
    return f"[{100 * pair[0]:+.2f}, {100 * pair[1]:+.2f}]"


def pv(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def render(res):
    g1, g2, c = res["groups"]["1"], res["groups"]["2"], res["constant"]
    lines = [
        "# 距离题里模型估计起多大作用：与常数估计对照",
        "",
        "**这是事后描述性分析，不属于任何预注册。** 2026-11-26 审阅 report 时有人指出，report 把距离规则写成"
        "“模型负责确定是哪一个物体”，但程序只是挑数值上最接近模型估计的候选距离，从没核对选中的物体。"
        "这里把模型估计换成一个常数，看逐题估计到底多带来多少分。没有调用模型，没有改动任何档案文件，"
        "各实验预注册的结论不受影响。",
        "",
        "## 做法",
        "",
        f"距离规则 C1 在 Mask3D 给出多个候选距离时，取对数尺度上离模型看图估计最近的候选（`{res['rule'].split(':')[0]}`）。"
        f"这里用开发集 {c['development_questions']} 道距离题参考答案的中位数 {c['value']:.2f} 米代替模型估计，"
        f"其余完全照旧，在两批留出题的多候选题上重新打分（第一批 {g1['n']} 题，第二批 {g2['n']} 题）。"
        f"用同一个函数重现了四个模型的全部 {res['validation']['archived_c1_choices_reproduced']} 个归档选择。",
        "",
        "## 结果",
        "",
        "模型估计减常数估计，单位是 MRA 分。方括号是按场景聚类的 95% 区间；p 来自符号翻转检验，括号里是同批四个模型的 "
        "Holm 校正值；两批合并用固定效应。",
        "",
        "| 模型 | 第一批 | p（Holm） | 第二批 | p（Holm） | 两批合并 [95% CI] |",
        "|---|---|---|---|---|---|",
    ]
    for m in MODELS:
        a = g1["models"][m]["estimate_minus_constant"]
        b = g2["models"][m]["estimate_minus_constant"]
        pool = res["pooled"][m]
        lines.append(f"| {m} | {pts(a['difference'], True)} {ci(a['scene_ci95'])} | {pv(a['p'])}（{pv(a['p_holm'])}） | "
                     f"{pts(b['difference'], True)} {ci(b['scene_ci95'])} | {pv(b['p'])}（{pv(b['p_holm'])}） | "
                     f"{pts(pool['estimate'], True)} {ci(pool['ci95'])} |")
    lines += [
        "",
        "多候选题上的 MRA（第一批 / 第二批）：",
        "",
        "| 做法 | " + " | ".join(MODELS) + " |",
        "|---|" + "---|" * len(MODELS),
        "| 只看图 | " + " | ".join(f"{pts(g1['models'][m]['frames_mra'])} / {pts(g2['models'][m]['frames_mra'])}"
                                   for m in MODELS) + " |",
        "| C1，用模型估计（路由器） | " + " | ".join(
            f"{pts(g1['models'][m]['router_mra'])} / {pts(g2['models'][m]['router_mra'])}" for m in MODELS) + " |",
        f"| C1，用常数 {c['value']:.2f} 米 | " + " | ".join(
            f"{pts(g1['constant_mra'])} / {pts(g2['constant_mra'])}" for _ in MODELS) + " |",
        "",
        f"最好的候选（离参考值最近）能得 {pts(g1['best_candidate_mra'])} 和 {pts(g2['best_candidate_mra'])} 分。"
        "选中最好候选的题数（第一批 / 第二批）："
        + "；".join(f"{m} {g1['models'][m]['picked_best']}/{g1['n']}、{g2['models'][m]['picked_best']}/{g2['n']}"
                   for m in MODELS)
        + f"；常数估计 {g1['constant_picked_best']}/{g1['n']}、{g2['constant_picked_best']}/{g2['n']}。",
        "",
        "## 怎么理解",
        "",
        "- 对 q3、q36 和 GPT-4o，模型的逐题估计在多候选题上明显比一个常数好，两批合并的区间都不含 0；对 Kimi，"
        "常数估计和它自己的估计差不多。",
        "- 对 Kimi 和 GPT-4o，只用常数挑候选也比它们自己看图的答案好，说明这部分收益来自候选距离本身，也就是几何；"
        "对 q36，常数在第二批反而比它看图差得多，它的收益主要靠自己的估计。模型估计的作用因模型而异。",
        "- 选中最好候选的比例：q3、q36、GPT-4o 按自己的估计在 "
        f"{min(res['groups'][g]['models'][m]['picked_best'] / res['groups'][g]['n'] for g in ('1', '2') for m in ('q3', 'q36', 'GPT-4o')):.0%} 到 "
        f"{max(res['groups'][g]['models'][m]['picked_best'] / res['groups'][g]['n'] for g in ('1', '2') for m in ('q3', 'q36', 'GPT-4o')):.0%} 之间，"
        f"Kimi 是 {g1['models']['Kimi']['picked_best'] / g1['n']:.0%} 和 {g2['models']['Kimi']['picked_best'] / g2['n']:.0%}，"
        f"常数估计是 {g1['constant_picked_best'] / g1['n']:.0%} 和 {g2['constant_picked_best'] / g2['n']:.0%}。",
        "- 程序比较的只是数值，没有核对选中的候选属于哪两个物体。所以只能说“模型估计帮助挑出更接近参考值的候选距离”，"
        "不能说“模型认出了是哪一个物体”。",
        "- 常数取自开发集的参考答案，这一点和面积系数一样；这是看过全部结果之后的比较，结论只作描述。",
        "",
        "## 复现",
        "",
        "在仓库根目录运行：",
        "",
        "```bash",
        "# 检查已提交的结果能否重现，不写任何文件",
        "python3 -B work/gpt4scene_smoke/results/distance_posthoc_constant/distance_constant.py",
        "# 把 JSON、本报告和摘要写进一个新目录",
        "python3 -B work/gpt4scene_smoke/results/distance_posthoc_constant/distance_constant.py --out local_runs/distance",
        "python3 -B -m pytest work/gpt4scene_smoke/results/distance_posthoc_constant",
        "```",
        "",
        "和 [area_posthoc_hull](../area_posthoc_hull/POSTHOC_AREA.md) 一样，需要本地的 VSI-Bench 参考表，"
        f"脚本会核对它的 SHA256。各输入文件的 SHA256 写在脚本里。逐题数值见 [{NAME}.json]({NAME}.json)。",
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
