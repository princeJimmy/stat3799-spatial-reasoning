"""Post-hoc check of the room-size results against ReVSI's re-annotated room areas.

VSI-Bench computes each room-size reference from the scan's point cloud, the same
reconstruction that the router's hull comes from. ReVSI (Zhang et al., ICML 2026) drew
room boundaries by hand against the raw videos. This script re-scores the archived
room-size answers of the four models, the raw hull and the calibrated hull of
area_posthoc_hull against ReVSI's areas wherever ReVSI covers the same scan, and, as a
sensitivity analysis, another scan of the same room.

Offline and descriptive: it reads archived files and revsi_room_areas.jsonl, a small
table extracted from a pinned ReVSI release and checked by digest. It makes no model
calls and changes no archived file. Without arguments it checks that the committed
results reproduce; --out DIR writes them to DIR; --extract FILE rebuilds the area table
from a local copy of ReVSI's metadata/3d_annotation.json and compares it.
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
sys.path.insert(0, str(HERE.parent / "area_posthoc_hull"))
import area_posthoc as ap  # noqa: E402  loaders, official MRA and the calibrated hull
from vsi_v1_analysis import holm, inference  # noqa: E402
from vsi_metric_confirm_v2_analysis import fixed_effect  # noqa: E402

MODELS = ap.MODELS
GROUPS = ap.GROUPS
NAME = "POSTHOC_REVSI"
AREAS = "revsi_room_areas.jsonl"
AREAS_SHA256 = "0242ea7ca29430f61ecea52d5b5f1a67674802369d5e1dd391e5ce4d05288a21"
REVSI = dict(
    dataset="3dlg-hcvc/ReVSI", revision="345a811321e2c9ec2b91a2e8df13e3a124584fa8",
    file="metadata/3d_annotation.json", bytes=3967724, license="apache-2.0",
    sha256="8f20c44a115e72e393bc71d31a1512696f88bd9d592c9e9bc6740d6bd7fc1377",
    url=("https://huggingface.co/datasets/3dlg-hcvc/ReVSI/raw/"
         "345a811321e2c9ec2b91a2e8df13e3a124584fa8/metadata/3d_annotation.json"),
    paper="Zhang, Chen, Tan, Mao, Chen and Chang, ReVSI, ICML 2026 (PMLR 306), arXiv:2604.24300",
)
SAMPLES = ("exact", "room")


# ---------------------------------------------------------------- the ReVSI area table

def shoelace(points):
    total = 0.0
    for (x1, y1, *_), (x2, y2, *_) in zip(points, points[1:] + points[:1]):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _crosses(p1, p2, p3, p4):
    d1, d2 = _cross(p3, p4, p1), _cross(p3, p4, p2)
    d3, d4 = _cross(p1, p2, p3), _cross(p1, p2, p4)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def is_simple(points):
    n = len(points)
    for i in range(n):
        for j in range(i + 1, n):
            if j - i <= 1 or (i == 0 and j == n - 1):
                continue
            if _crosses(points[i], points[(i + 1) % n], points[j], points[(j + 1) % n]):
                return False
    return True


def scene_order():
    """Held-out room-size scenes, then development ones, each sorted."""
    held = sorted({a["scene"] for a in ap.answers().values()})
    dev = sorted({r["scene"] for r in ap.development()[0]})
    return held + dev


def extract(annotation, scenes):
    """Rows of the area table: the same scan first, then other scans of the same room."""
    scannet = [s for s in annotation if s.get("dataset") == "ScanNetv2"]
    lines = []
    for scene in scenes:
        matches = ([(s, "exact") for s in scannet if s["scene_id"] == scene]
                   + [(s, "same_room") for s in scannet
                      if s["scene_id"] != scene and s["scene_id"][:9] == scene[:9]])
        for s, match in matches:
            poly = s.get("scene_area_2d_polygon")
            row = [scene, s["scene_id"], match, s.get("scene_area_type"),
                   float(f"{shoelace(poly):.6f}") if poly else None,
                   len(poly) if poly else 0, is_simple(poly) if poly else None]
            lines.append(json.dumps(row, separators=(",", ":")))
    return "\n".join(lines) + "\n"


def areas():
    text = (HERE / AREAS).read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != AREAS_SHA256:
        raise ValueError(f"{AREAS} differs from its recorded digest")
    table = {}
    for line in text.splitlines():
        scene, revsi_scene, match, kind, area, points, simple = json.loads(line)
        if area is not None:
            table.setdefault(scene, {}).setdefault(match, dict(
                revsi_scene=revsi_scene, match=match, kind=kind, area=area, points=points, simple=simple))
    return table


def pick(table, scene, sample):
    found = table.get(scene, {})
    if "exact" in found:
        return found["exact"]
    return found.get("same_room") if sample == "room" else None


# ---------------------------------------------------------------- analysis

def paired(deltas, scenes):
    stats = inference(deltas, scenes, permutations=True)
    return dict(n=stats["n"], difference=stats["difference"], ci95=stats["ci95"], scene_ci95=stats["scene_ci95"],
                p=stats["p"], better=sum(d > 0 for d in deltas), worse=sum(d < 0 for d in deltas),
                tie=sum(d == 0 for d in deltas))


def agreement(records):
    """How often the two references agree within 10%, and where VSI-Bench is far smaller."""
    out = {}
    for sample in SAMPLES:
        rows = [r for r in records if sample == "room" or r["match"] == "exact"]
        out[sample] = dict(n=len(rows),
                           within_10pct=sum(abs(r["vsi_reference"] / r["revsi_reference"] - 1) < 0.10 for r in rows),
                           vsi_below_80pct=[r["scene"] for r in rows if r["vsi_reference"] / r["revsi_reference"] < 0.8])
    return out


def ratio_summary(values):
    return dict(median=float(np.median(values)), q25=float(np.percentile(values, 25)),
                q75=float(np.percentile(values, 75)))


def analyze(reference_path=None):
    base = ap.analyze(reference_path)
    table = areas()
    c_vsi = base["coefficient"]["value"]
    dev_rows = ap.development()[0]
    dev_cover = [dict(r, reference=pick(table, r["scene"], "exact")["area"]) for r in dev_rows
                 if pick(table, r["scene"], "exact")]
    c_revsi = ap.coefficient(dev_cover)
    development = dict(
        n=len(dev_rows), covered=len(dev_cover), coefficient_revsi=c_revsi, coefficient_vsi=c_vsi,
        vsi_over_revsi=ratio_summary([r["reference"] / x["reference"] for r in dev_rows for x in dev_cover
                                      if x["qid"] == r["qid"]]))

    per_question, samples = [], {}
    for sample in SAMPLES:
        groups, deltas = {}, {m: {k: {} for k in ("router_vs_frames", "hull_vs_router")} for m in MODELS}
        deltas_vsi = {m: {k: {} for k in ("router_vs_frames", "hull_vs_router")} for m in MODELS}
        for g in GROUPS:
            rows = [r for r in base["per_question"] if r["group"] == g and pick(table, r["scene"], sample)]
            y = {r["qid"]: pick(table, r["scene"], sample)["area"] for r in rows}
            scenes = [r["scene"] for r in rows]
            kinds = [pick(table, r["scene"], sample) for r in rows]
            summary = dict(
                n=len(rows), of=sum(r["group"] == g for r in base["per_question"]),
                all_room=sum(k["kind"] == "all_room" for k in kinds),
                single_room=sum(k["kind"] == "single_room" for k in kinds),
                other_scan=sum(k["match"] == "same_room" for k in kinds),
                vsi_over_revsi=ratio_summary([r["reference"] / y[r["qid"]] for r in rows]),
                vsi_below_revsi=sum(r["reference"] < y[r["qid"]] for r in rows),
                hull_over_revsi=ratio_summary([r["hull"] / y[r["qid"]] for r in rows]),
                mra=dict(vsi=dict(hull=float(np.mean([r["scores"]["hull"] for r in rows])),
                                  calibrated_hull=float(np.mean([r["scores"]["calibrated_hull"] for r in rows]))),
                         revsi=dict(hull=float(np.mean([ap.mra(r["hull"], y[r["qid"]]) for r in rows])),
                                    calibrated_hull=float(np.mean([ap.mra(r["calibrated_hull"], y[r["qid"]])
                                                                   for r in rows])),
                                    calibrated_hull_revsi_fit=float(np.mean([ap.mra(c_revsi * r["hull"], y[r["qid"]])
                                                                             for r in rows])))),
                models={})
            for m in MODELS:
                vsi = {k: [r["models"][m]["scores"][k] for r in rows] for k in ("image_only", "router")}
                rev = {k: [ap.mra(r["models"][m][k if k == "image_only" else "router"], y[r["qid"]]) for r in rows]
                       for k in ("image_only", "router")}
                hull_vsi = [r["scores"]["calibrated_hull"] for r in rows]
                hull_rev = [ap.mra(r["calibrated_hull"], y[r["qid"]]) for r in rows]
                d = dict(router_vs_frames=[a - b for a, b in zip(rev["router"], rev["image_only"])],
                         hull_vs_router=[a - b for a, b in zip(hull_rev, rev["router"])])
                dv = dict(router_vs_frames=[a - b for a, b in zip(vsi["router"], vsi["image_only"])],
                          hull_vs_router=[a - b for a, b in zip(hull_vsi, vsi["router"])])
                for k in d:
                    deltas[m][k][g], deltas_vsi[m][k][g] = d[k], dv[k]
                answers = [ap.number(r["models"][m]["image_only"]) for r in rows]
                valid = [(x, y[r["qid"]]) for x, r in zip(answers, rows) if x is not None and x > 0]
                summary["models"][m] = dict(
                    mra=dict(vsi={k: float(np.mean(v)) for k, v in vsi.items()},
                             revsi={k: float(np.mean(v)) for k, v in rev.items()}),
                    router_vs_frames=dict(vsi=paired(dv["router_vs_frames"], scenes),
                                          revsi=paired(d["router_vs_frames"], scenes)),
                    hull_vs_router=dict(vsi=paired(dv["hull_vs_router"], scenes),
                                        revsi=paired(d["hull_vs_router"], scenes)),
                    sign_flips=sum((a > 0 > b) or (a < 0 < b)
                                   for a, b in zip(dv["router_vs_frames"], d["router_vs_frames"])),
                    model_over_revsi=ratio_summary([x / t for x, t in valid]), answered=len(valid),
                    unanswered=sum(ap.number(r["models"][m]["router"]) is None for r in rows))
            for family in ("router_vs_frames", "hull_vs_router"):
                adjusted = holm([summary["models"][m][family]["revsi"]["p"] for m in MODELS])
                for m, p in zip(MODELS, adjusted, strict=True):
                    summary["models"][m][family]["revsi"]["p_holm"] = p
            groups[str(g)] = summary
            if sample == "room":
                for r in rows:
                    hit = pick(table, r["scene"], sample)
                    per_question.append(dict(
                        qid=r["qid"], group=g, scene=r["scene"], revsi_scene=hit["revsi_scene"], match=hit["match"],
                        kind=hit["kind"], vsi_reference=r["reference"], revsi_reference=hit["area"],
                        hull=r["hull"], calibrated_hull=r["calibrated_hull"],
                        scores_revsi=dict(hull=ap.mra(r["hull"], hit["area"]),
                                          calibrated_hull=ap.mra(r["calibrated_hull"], hit["area"]),
                                          **{m: dict(image_only=ap.mra(r["models"][m]["image_only"], hit["area"]),
                                                     router=ap.mra(r["models"][m]["router"], hit["area"]))
                                             for m in MODELS})))
        pooled = {m: {k: dict(revsi=fixed_effect([(str(g), deltas[m][k][g]) for g in GROUPS]),
                              vsi=fixed_effect([(str(g), deltas_vsi[m][k][g]) for g in GROUPS]))
                      for k in ("router_vs_frames", "hull_vs_router")} for m in MODELS}
        samples[sample] = dict(groups=groups, pooled=pooled)

    return dict(
        analysis="area_posthoc_revsi", date="2026-11-26",
        status="post-hoc descriptive analysis; not preregistered; no model calls; archived files unchanged",
        units="MRA and differences on the 0-1 scale; reports multiply by 100",
        revsi=REVSI, area_table=dict(file=AREAS, sha256=AREAS_SHA256,
                                     extraction="shoelace area of scene_area_2d_polygon, rounded to 6 decimals"),
        base=dict(analysis="area_posthoc_hull", coefficient=c_vsi, sources=base["sources"],
                  reference=base["reference"], validation=base["validation"]),
        samples_defined=dict(exact="ReVSI annotates the same ScanNet scan",
                             room="as exact, plus another scan of the same room when the same scan is missing"),
        development=development, samples=samples, agreement=agreement(per_question), per_question=per_question)


# ---------------------------------------------------------------- report

def pts(x, sign=False):
    return f"{100 * x:+.1f}" if sign else f"{100 * x:.1f}"


def ci(pair):
    return f"[{100 * pair[0]:+.1f}, {100 * pair[1]:+.1f}]"


def pv(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def _q(s, g):
    return s["groups"][str(g)]


def render(res):
    ex, rm, dev = res["samples"]["exact"], res["samples"]["room"], res["development"]
    e1, e2, r1, r2 = _q(ex, 1), _q(ex, 2), _q(rm, 1), _q(rm, 2)
    flips_e = sum(_q(ex, g)["models"][m]["sign_flips"] for g in GROUPS for m in MODELS)
    pairs_e = sum(_q(ex, g)["n"] for g in GROUPS) * len(MODELS)
    flips_r = sum(_q(rm, g)["models"][m]["sign_flips"] for g in GROUPS for m in MODELS)
    pairs_r = sum(_q(rm, g)["n"] for g in GROUPS) * len(MODELS)
    lines = [
        "# 面积题按 ReVSI 复核面积重算",
        "",
        "**这是事后描述性分析，不属于任何预注册。** 2026-11-26 审阅 report 时有人指出：第二批第 3831 题"
        "（scene0088_01）按 VSI-Bench 的参考值，路由器把 GPT-4o 的面积题得分从 0 提到 0.7；按 ReVSI 的复核值，"
        "同一对回答却从 1.0 降到 0.5。这里把全部可核对的面积题都按 ReVSI 重算一遍。没有调用模型，没有改动任何档案文件，"
        "各实验预注册的结论不受影响。",
        "",
        "## 为什么要重算",
        "",
        "VSI-Bench 的房间面积是用场景点云的 alpha shape 算出来的；路由器用的凸包也来自同一份扫描。"
        "扫描漏掉房间的一部分时，参考值和凸包会一起出错，这时往几何靠拢可能抬高基准分数，却离真实房间更远。"
        f"[ReVSI]({'https://arxiv.org/abs/2604.24300'})（{REVSI['paper']}）对照原视频人工标出房间边界，"
        "和扫描重建没有共同来源，所以可以用来检查这种情况有多常见。",
        "",
        "## 数据与匹配",
        "",
        f"ReVSI 的标注取自 HuggingFace 数据集 `{REVSI['dataset']}`，修订 `{REVSI['revision'][:8]}`，"
        f"文件 `{REVSI['file']}`（{REVSI['bytes']:,} 字节，SHA256 `{REVSI['sha256'][:16]}…`，许可证 Apache-2.0，"
        f"副本见 [LICENSE-ReVSI-Apache-2.0.txt](LICENSE-ReVSI-Apache-2.0.txt)）。"
        f"[{AREAS}]({AREAS}) 只保留本项目用到的场景：房间边界多边形的面积、边界类型和匹配方式。"
        "按 ReVSI 页面上的两个例子核对，scene0441_00 算得 9.86（页面 9.9），scene0088_02 算得 29.21（页面 29.2）。",
        "",
        "ScanNet 对同一个房间常有多次扫描。主分析只用 ReVSI 标注了同一次扫描的题（下称“同扫描”）；"
        "敏感性分析再加上 ReVSI 只标注了同一房间另一次扫描的题（下称“同房间”）。3831 题属于后者：VSI-Bench 用 "
        "scene0088_01，ReVSI 收的是 scene0088_02。",
        "",
        "| 题集 | 面积题 | 同扫描 | 同房间（含同扫描） |",
        "|---|---:|---:|---:|",
        f"| 第一批 | {e1['of']} | {e1['n']} | {r1['n']} |",
        f"| 第二批 | {e2['of']} | {e2['n']} | {r2['n']} |",
        f"| 开发集 | {dev['n']} | {dev['covered']} | — |",
        "",
        "## 两套参考值差多少",
        "",
        "| 样本 | 批次 | VSI-Bench ÷ ReVSI 中位数 [四分位] | VSI-Bench 更小的题 |",
        "|---|---|---|---:|",
    ]
    for label, s in (("同扫描", ex), ("同房间", rm)):
        for g in GROUPS:
            q = _q(s, g)
            v = q["vsi_over_revsi"]
            lines.append(f"| {label} | 第{'一二'[g - 1]}批 | {v['median']:.3f} [{v['q25']:.3f}, {v['q75']:.3f}] | "
                         f"{q['vsi_below_revsi']}/{q['n']} |")
    lines += [
        "",
        f"同扫描的 {sum(_q(ex, g)['n'] for g in GROUPS)} 题中有 {res['agreement']['exact']['within_10pct']} 题两套参考值相差不到一成"
        f"（同房间样本为 {res['agreement']['room']['within_10pct']}/{sum(_q(rm, g)['n'] for g in GROUPS)}），"
        "VSI-Bench 的中位数还略大。VSI-Bench 比 ReVSI 小两成以上的只有 "
        f"{'、'.join(res['agreement']['room']['vsi_below_80pct'])}，ReVSI 页面上那几个例子属于这种少数情况。",
        "",
        "## 路由器对只看图",
        "",
        "路由器减只看图，单位是 MRA 分。同一批题分别按两套参考值打分；方括号是逐题 bootstrap 95% 区间，"
        "p 为 ReVSI 下的符号翻转检验，括号里是同批四个模型的 Holm 校正值。",
        "",
        "| 模型 | 第一批 VSI-Bench → ReVSI | p（Holm） | 第二批 VSI-Bench → ReVSI | p（Holm） | 合并（ReVSI） |",
        "|---|---|---|---|---|---|",
    ]
    for m in MODELS:
        a, b = _q(ex, 1)["models"][m]["router_vs_frames"], _q(ex, 2)["models"][m]["router_vs_frames"]
        pool = ex["pooled"][m]["router_vs_frames"]["revsi"]
        lines.append(f"| {m} | {pts(a['vsi']['difference'], True)} → {pts(a['revsi']['difference'], True)} "
                     f"{ci(a['revsi']['ci95'])} | {pv(a['revsi']['p'])}（{pv(a['revsi']['p_holm'])}） | "
                     f"{pts(b['vsi']['difference'], True)} → {pts(b['revsi']['difference'], True)} "
                     f"{ci(b['revsi']['ci95'])} | {pv(b['revsi']['p'])}（{pv(b['revsi']['p_holm'])}） | "
                     f"{pts(pool['estimate'], True)} {ci(pool['ci95'])} |")
    lines += [
        "",
        "换成 ReVSI 后，路由器的提升依然很大。第二批能按同一次扫描核对的只有 "
        f"{e2['n']} 题，单批检验把握度低；两批合并后，四个模型的区间都不含 0。逐题看，路由器“比只看图好还是差”的方向，在 {pairs_e} 个“模型 × 题”"
        f"里只有 {flips_e} 个随参考值翻转（同房间样本为 {flips_r}/{pairs_r}）；3831 题属于这少数情况。",
        "",
        "## 校准凸包对路由器",
        "",
        "校准凸包减路由器，同一批题、两套参考值，两批合并（固定效应）。",
        "",
        "| 模型 | 同扫描：VSI-Bench → ReVSI | 同房间：VSI-Bench → ReVSI |",
        "|---|---|---|",
    ]
    for m in MODELS:
        a, b = ex["pooled"][m]["hull_vs_router"], rm["pooled"][m]["hull_vs_router"]
        lines.append(f"| {m} | {pts(a['vsi']['estimate'], True)} {ci(a['vsi']['ci95'])} → "
                     f"{pts(a['revsi']['estimate'], True)} {ci(a['revsi']['ci95'])} | "
                     f"{pts(b['vsi']['estimate'], True)} {ci(b['vsi']['ci95'])} → "
                     f"{pts(b['revsi']['estimate'], True)} {ci(b['revsi']['ci95'])} |")
    kimi_un = sum(_q(ex, g)["models"]["Kimi"]["unanswered"] for g in GROUPS)
    lines += [
        "",
        "按 VSI-Bench，校准凸包在这批题上对四个模型都占优；换成 ReVSI 后，对 q3 的优势消失，对 q36 和 Kimi 缩小，"
        "对 GPT-4o 略有增加；同扫描样本中，除 Kimi 外区间都含 0。Kimi 的差距有一部分来自它没作答的题（同扫描样本中 "
        f"{kimi_un} 道）。用 ReVSI 的 {dev['covered']} 道开发题重新拟合凸包系数，得到 {dev['coefficient_revsi']:.3f}"
        f"（原为 {dev['coefficient_vsi']:.3f}），校准凸包在 ReVSI 下的得分为 "
        f"{pts(e1['mra']['revsi']['calibrated_hull_revsi_fit'])} 和 {pts(e2['mra']['revsi']['calibrated_hull_revsi_fit'])}"
        f"（原系数为 {pts(e1['mra']['revsi']['calibrated_hull'])} 和 {pts(e2['mra']['revsi']['calibrated_hull'])}），"
        "结论不变。",
        "",
        "## 偏差方向",
        "",
        f"相对 ReVSI，凸包同样偏大：同扫描样本中凸包 ÷ ReVSI 的中位数为 {e1['hull_over_revsi']['median']:.3f} 和 "
        f"{e2['hull_over_revsi']['median']:.3f}。模型只看图的答案也同样偏大，四个模型在两批中的中位数为 "
        f"{min(_q(ex, g)['models'][m]['model_over_revsi']['median'] for g in GROUPS for m in MODELS):.2f} 到 "
        f"{max(_q(ex, g)['models'][m]['model_over_revsi']['median'] for g in GROUPS for m in MODELS):.2f}。"
        "所以“凸包和模型都高估面积”这一点，换参考值后依然成立。",
        "",
        "## 怎么理解",
        "",
        "- 路由器在面积题上对只看图的提升，不依赖 VSI-Bench 参考值的算法：按独立的人工复核面积，提升依然很大。",
        "- 3831 这样“基准分数升高、离复核值更远”的题确实存在，但很少见。",
        "- [面积事后对照](../area_posthoc_hull/POSTHOC_AREA.md)里“只用校准凸包比融合更好”的结论依赖参考值："
        "它相当一部分来自凸包与 VSI-Bench 参考值同源。按 ReVSI（同扫描样本），两种做法在三个模型上没有可分辨的差别。",
        "- 局限：只有不到一半的留出面积题能按同一次扫描核对，第二批尤其少；ReVSI 有的场景只标了主房间"
        "（single_room），而 VSI-Bench 问的是整个空间；ReVSI 的人工边界本身也有误差。这些都是事后比较，结论只作描述。",
        "",
        "## 复现",
        "",
        "在仓库根目录运行：",
        "",
        "```bash",
        "# 检查已提交的结果能否重现，不写任何文件",
        "python3 -B work/gpt4scene_smoke/results/area_posthoc_revsi/area_revsi.py",
        "# 把 JSON、本报告和摘要写进一个新目录",
        "python3 -B work/gpt4scene_smoke/results/area_posthoc_revsi/area_revsi.py --out local_runs/area_revsi",
        "# 用本地下载的 ReVSI 标注重建面积表并比对",
        "python3 -B work/gpt4scene_smoke/results/area_posthoc_revsi/area_revsi.py --extract 3d_annotation.json",
        "python3 -B -m pytest work/gpt4scene_smoke/results/area_posthoc_revsi",
        "```",
        "",
        "前两条命令和 [area_posthoc_hull](../area_posthoc_hull/POSTHOC_AREA.md) 一样，需要本地的 VSI-Bench 参考表。"
        f"ReVSI 原文件可从 {REVSI['url']} 下载，脚本会核对它的大小和 SHA256。逐题数值见 [{NAME}.json]({NAME}.json)。",
        "",
    ]
    return "\n".join(lines)


def outputs(res):
    body = json.dumps(res, ensure_ascii=False, indent=1) + "\n"
    report = render(res)
    digests = "".join(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n"
                      for name, text in ((f"{NAME}.md", report), (f"{NAME}.json", body)))
    return {f"{NAME}.json": body, f"{NAME}.md": report, f"{NAME}.sha256": digests}


def check_extract(path):
    data = Path(path).read_bytes()
    if len(data) != REVSI["bytes"] or hashlib.sha256(data).hexdigest() != REVSI["sha256"]:
        raise SystemExit(f"{path} is not the pinned ReVSI file")
    text = extract(json.loads(data), scene_order())
    same = text == (HERE / AREAS).read_text(encoding="utf-8")
    print("area table matches the ReVSI file" if same else "area table differs from the ReVSI file")
    return 0 if same else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", help="VSI-Bench test_debiased.parquet (default: path in selection.json)")
    parser.add_argument("--out", help="write the outputs to this new or empty directory")
    parser.add_argument("--extract", help="local copy of ReVSI metadata/3d_annotation.json to rebuild the area table")
    args = parser.parse_args(argv)
    if args.extract:
        return check_extract(args.extract)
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
