"""Post-hoc account of what the router's confirmed gains cover.

Three questions raised in review of the report, answered from archived files:
1. How independent are the two held-out sets from the development set?
2. How large is the gain once the tasks the router leaves unchanged are counted?
3. The object-list rule (gain of at least 3 points with a lower bound above zero) was
   introduced for Kimi and GPT-4o; the two Qwen runs attached the list unconditionally.
   What would the Qwen results be under the later rule?

Offline and descriptive: it reads archived scores and question lists, checks their
digests, needs no reference answers beyond those already scored, makes no model calls
and changes no archived file. Without arguments it checks that the committed results
reproduce; --out DIR writes them to DIR.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent
sys.path.insert(0, str(RESULTS.parent))
from vsi_v1_analysis import inference  # noqa: E402  same helpers as the router analysis
from vsi_metric_confirm_v2_analysis import fixed_effect  # noqa: E402

NAME = "POSTHOC_SCOPE"
MODELS = ("q3", "q36", "Kimi", "GPT-4o")
GROUPS = (1, 2)
METRIC = ("object_abs_distance", "room_size_estimation", "object_size_estimation")
SIZE = "object_size_estimation"
RULE = dict(min_gain=0.03, ci_lower_above=0.0)
SOURCES = {
    "gpt4o_vsi_v1/predictions_A.json": "127cf6c32197d5850539d54453941c2d8007cedf2085e7002f0fb73806100fb7",
    "gpt4o_vsi_v1/predictions_B.json": "351d9e69eaa0166a59ade6e9fb51824de2386a728d4078c4ed8e85fbed148cb3",
    "gpt4o_vsi_v1/scores_A.json": "842a0cc644ef962f2835b7b099132ecb62a4765a0152ac72edfd2e05346eff54",
    "gpt4o_vsi_v1/calibration_values.json": "003d53f45f93770ac3677b0100d280b5b4628fb068f8b0082c52b29eaf6bcbd9",
    "routed_confirm_v1/per_question.json": "6b7c58a06e6afefb394d9d41a49892d9a382c7693c629f6560dc93cd19f4e768",
    "routed_confirm_q3_v1/per_question.json": "4a9ee5ad7eb44c6d4cbb73f6f53a20948a1cfcf2e10703de2542e7f6cc42be57",
    "routed_confirm_kimi_v1/amended/per_question.json": "f9257cfab9ed4584addb9e16d36ec78853be119a9a68fc72e762930262f2c678",
    "routed_confirm_kimi_v1/amended/calibration_values.json": "ff586db531db9d8b012f2996629ef51d5dd643d9438b7c070653708f7e7aca15",
    "vsi_objlist_v1/paired_scores.json": "21bb4656cb8eacf8189d029d4111e39c2149b84995051d4875bdfa5eb5a0574c",
}


def load(name):
    path = RESULTS / name
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCES[name]:
        raise ValueError(f"Source digest differs: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def question_sets():
    held = [r for r in load("gpt4o_vsi_v1/predictions_A.json")["predictions"] if r.get("group") in GROUPS]
    dev = [r for r in load("gpt4o_vsi_v1/predictions_B.json")["rows"] if r["split"] == "dev"]
    dev_scenes = {r["scene_id"] for r in dev}
    dev_ids = {r["qid"] for r in dev}
    out = dict(development=dict(questions=len(dev_ids), scenes=len(dev_scenes)))
    scenes = {}
    for g in GROUPS:
        allq = {r["qid"]: r["scene_id"] for r in held if r["group"] == g}
        metric = {r["qid"]: r["scene_id"] for r in held if r["group"] == g and r["question_type"] in METRIC}
        scenes[g] = set(metric.values())
        out[f"set{g}"] = dict(
            questions=len(allq), scenes=len(set(allq.values())),
            scenes_in_development=len(set(allq.values()) & dev_scenes),
            metric_questions=len(metric), metric_scenes=len(set(metric.values())),
            metric_scenes_in_development=len(set(metric.values()) & dev_scenes),
            metric_questions_from_development_scenes=sum(s in dev_scenes for s in metric.values()),
            metric_scenes_not_in_development=sorted(set(metric.values()) - dev_scenes),
            question_ids_shared_with_development=len(set(allq) & dev_ids))
    out["scenes_shared_between_sets"] = len(scenes[1] & scenes[2])
    return out


def per_question_scores():
    rows = {}
    for model, name in (("q3", "routed_confirm_q3_v1"), ("q36", "routed_confirm_v1")):
        rows[model] = [dict(group=r["group"], qid=r["qid"], scene=r["scene"], task=r["task"], R=r["scores"]["R"],
                            route=r["scores"]["route"]) for r in load(f"{name}/per_question.json")]
    rows["Kimi"] = [dict(group=r["group"], qid=r["qid"], scene=r["scene_id"], task=r["question_type"],
                         R=r["scores"]["R"], route=r["scores"]["route"])
                    for r in load("routed_confirm_kimi_v1/amended/per_question.json")["primary"]]
    rows["GPT-4o"] = [dict(group=r["group"], qid=r["qid"], scene=r["scene_id"], task=r["question_type"],
                           R=r["scores"]["R"], route=r["scores"]["route"])
                      for r in load("gpt4o_vsi_v1/scores_A.json")["by_parser"]["numeric"]["per_question"]]
    ids = {m: sorted((r["group"], r["qid"]) for r in v) for m, v in rows.items()}
    if any(ids[m] != ids["q3"] for m in MODELS):
        raise ValueError("The four models were not scored on the same held-out questions")
    return rows


def dev_list_gains():
    paired = load("vsi_objlist_v1/paired_scores.json")
    out = {}
    for model in ("q3", "q36"):
        base = {r["qid"]: r for r in paired[f"{model}_R_G32"] if r["question_type"] == SIZE}
        listed = {r["qid"]: r for r in paired[f"{model}_RL"] if r["question_type"] == SIZE}
        qids = sorted(set(base) & set(listed))
        stats = inference([listed[q]["score"] - base[q]["score"] for q in qids], [base[q]["scene_id"] for q in qids])
        out[model] = dict(n=len(qids), difference=stats["difference"], ci95=stats["ci95"],
                          as_run="attached unconditionally (routed_confirm preregistration)")
    kimi = load("routed_confirm_kimi_v1/amended/calibration_values.json")["primary"]["size"]
    gpt = load("gpt4o_vsi_v1/calibration_values.json")["by_parser"]["numeric"]["size"]
    for model, s in (("Kimi", kimi), ("GPT-4o", gpt)):
        out[model] = dict(n=s["n"], difference=s["difference"], ci95=s["ci95"], as_run="enabled by the rule")
    for v in out.values():
        v["meets_rule"] = v["difference"] >= RULE["min_gain"] - 1e-12 and v["ci95"][0] > RULE["ci_lower_above"]
    return out


def analyze():
    sets = question_sets()
    scores = per_question_scores()
    gains = {}
    for m in MODELS:
        gains[m] = {}
        for g in GROUPS:
            rows = [r for r in scores[m] if r["group"] == g]
            delta = float(np.mean([r["route"] - r["R"] for r in rows]))
            entry = dict(metric_questions=len(rows), metric_gain=delta)
            total = sets[f"set{g}"]["questions"]
            entry.update(all_questions=total, all_questions_gain=delta * len(rows) / total)
            gains[m][str(g)] = entry
    rules = dev_list_gains()
    sensitivity = {}
    for m in MODELS:
        if rules[m]["meets_rule"]:
            continue
        per_group, deltas = {}, {}
        for g in GROUPS:
            rows = [r for r in scores[m] if r["group"] == g]
            full = [r["route"] - r["R"] for r in rows]
            without = [0.0 if r["task"] == SIZE else r["route"] - r["R"] for r in rows]
            sc = [r["scene"] for r in rows]
            a, b = inference(full, sc, permutations=True), inference(without, sc, permutations=True)
            per_group[str(g)] = dict(as_run=dict(difference=a["difference"], ci95=a["ci95"], p=a["p"]),
                                     without_list=dict(difference=b["difference"], ci95=b["ci95"], p=b["p"],
                                                       scene_ci95=b["scene_ci95"]))
            deltas[g] = (full, without)
        sensitivity[m] = dict(groups=per_group,
                              pooled=dict(as_run=fixed_effect([(str(g), deltas[g][0]) for g in GROUPS]),
                                          without_list=fixed_effect([(str(g), deltas[g][1]) for g in GROUPS])))
    return dict(
        analysis="router_scope_posthoc", date="2026-11-26",
        status="post-hoc descriptive analysis; not preregistered; no model calls; archived files unchanged",
        units="MRA and differences on the 0-1 scale; reports multiply by 100",
        sources=SOURCES, metric_tasks=list(METRIC), list_rule=RULE,
        statistics=("vsi_v1_analysis.inference: 1,000 paired bootstrap draws, 10,000 sign flips and a scene "
                    "bootstrap, seed 0; vsi_metric_confirm_v2_analysis.fixed_effect across the two sets"),
        question_sets=sets, gains=gains, dev_list_gains=rules, without_list=sensitivity)


# ---------------------------------------------------------------- report

def pts(x, sign=False):
    return f"{100 * x:+.2f}" if sign else f"{100 * x:.2f}"


def ci(pair):
    return f"[{100 * pair[0]:+.2f}, {100 * pair[1]:+.2f}]"


def render(res):
    s, gains, rules = res["question_sets"], res["gains"], res["dev_list_gains"]
    s1, s2, dev = s["set1"], s["set2"], s["development"]
    lines = [
        "# 路由器结果覆盖什么：两批留出题的独立性、涨幅的分母与清单规则",
        "",
        "**这是事后描述性分析，不属于任何预注册。** 2026-11-26 审阅 report 时有人指出三点："
        "第一批留出题和开发集共用场景；9–19 分只是三类度量题的涨幅；清单的启用规则在实验中途改过。"
        "这里用已归档的题目清单和逐题分数把这三点算清楚。没有调用模型，没有改动任何档案文件，"
        "各实验预注册的结论不受影响。",
        "",
        "## 两批留出题和开发集的关系",
        "",
        "| 题集 | 题数 | 场景数 | 其中也在开发集的场景 | 来自开发集场景的题 |",
        "|---|---:|---:|---:|---:|",
        f"| 开发集（VSI-B） | {dev['questions']} | {dev['scenes']} | — | — |",
        f"| 第一批：全部题 | {s1['questions']} | {s1['scenes']} | {s1['scenes_in_development']} | — |",
        f"| 第一批：度量题 | {s1['metric_questions']} | {s1['metric_scenes']} | {s1['metric_scenes_in_development']} | "
        f"{s1['metric_questions_from_development_scenes']} |",
        f"| 第二批：度量题 | {s2['metric_questions']} | {s2['metric_scenes']} | {s2['metric_scenes_in_development']} | "
        f"{s2['metric_questions_from_development_scenes']} |",
        "",
        f"两批题目都没有和开发集重复（共同题号 {s1['question_ids_shared_with_development']} 和 "
        f"{s2['question_ids_shared_with_development']}），两批之间也没有共同场景。"
        f"第一批 {s1['metric_questions']} 道度量题分布在 {s1['metric_scenes']} 个场景，其中 "
        f"{s1['metric_scenes_in_development']} 个在开发集里出现过，只有 {', '.join(s1['metric_scenes_not_in_development'])} "
        f"例外。所以第一批检验的是“开发场景里的新题”，第二批的 {s2['metric_scenes']} 个场景才是没见过的新场景。"
        f"report 表 1 中第一批的 {s1['scenes']} 个场景是全部 {s1['questions']} 题的场景数，度量题实际是 "
        f"{s1['metric_scenes']} 个。此外，两批的距离题和面积题参考答案此前都用于评估过 HYB，"
        "见 [routed_confirm_v1/DISCLOSURE.md](../routed_confirm_v1/DISCLOSURE.md)；四个模型用的也是同一批题。",
        "",
        "## 9–19 分的分母",
        "",
        "路由器只改距离、面积、尺寸三类度量题，其余题沿用看图答案。下表把第一批全部题逐题等权平均；"
        "第二批只有度量题，两种算法相同。",
        "",
        f"| 模型 | 第一批度量题（{s1['metric_questions']} 题） | 第一批全部题（{s1['questions']} 题） | "
        f"第二批（{s2['metric_questions']} 题） |",
        "|---|---:|---:|---:|",
    ]
    for m in MODELS:
        a, b = gains[m]["1"], gains[m]["2"]
        lines.append(f"| {m} | {pts(a['metric_gain'], True)} | {pts(a['all_questions_gain'], True)} | "
                     f"{pts(b['metric_gain'], True)} |")
    lo = min(gains[m]["1"]["all_questions_gain"] for m in MODELS)
    hi = max(gains[m]["1"]["all_questions_gain"] for m in MODELS)
    lines += [
        "",
        f"按第一批全部题算，四个模型的涨幅是 {pts(lo)} 到 {pts(hi)} 分。所以 9–19 分必须和“三类度量题”写在一起。",
        "",
        "## 清单规则的变化",
        "",
        "Kimi 和 GPT-4o 的校准计划规定：开发集上附清单的增益至少 3 分、且按题区间下限大于 0，才附清单。"
        "两个千问模型的路由器在这条规则出现之前就固定附清单。下表是四个模型在开发集尺寸题上的增益。",
        "",
        "| 模型 | 开发集尺寸题 | 附清单增益 [95% CI] | 按后来的规则 | 实际做法 |",
        "|---|---:|---|---|---|",
    ]
    as_run = {"attached unconditionally (routed_confirm preregistration)": "固定附清单", "enabled by the rule": "按规则启用"}
    for m in MODELS:
        v = rules[m]
        lines.append(f"| {m} | {v['n']} | {pts(v['difference'], True)} {ci(v['ci95'])} | "
                     f"{'启用' if v['meets_rule'] else '不启用'} | {as_run[v['as_run']]} |")
    for m, sens in res["without_list"].items():
        g1, g2, pool = sens["groups"]["1"], sens["groups"]["2"], sens["pooled"]
        lines += [
            "",
            f"只有 {m} 按后来的规则不会附清单。让它的尺寸题沿用看图答案，主假设 H1 的变化如下：",
            "",
            "| 批次 | 实际（附清单） | 不附清单 |",
            "|---|---|---|",
            f"| 第一批 | {pts(g1['as_run']['difference'], True)} {ci(g1['as_run']['ci95'])} | "
            f"{pts(g1['without_list']['difference'], True)} {ci(g1['without_list']['ci95'])} |",
            f"| 第二批 | {pts(g2['as_run']['difference'], True)} {ci(g2['as_run']['ci95'])} | "
            f"{pts(g2['without_list']['difference'], True)} {ci(g2['without_list']['ci95'])} |",
            f"| 两批合并 | {pts(pool['as_run']['estimate'], True)} {ci(pool['as_run']['ci95'])} | "
            f"{pts(pool['without_list']['estimate'], True)} {ci(pool['without_list']['ci95'])} |",
            "",
            "结论几乎不变。",
        ]
    lines += [
        "",
        "## 怎么理解",
        "",
        "- 外部泛化的主要证据来自第二批的 40 个新场景；第一批说明的是同一批房间里换了题仍然有效。",
        "- 四个模型用的是同一批题，两个千问又出自同一家公司，所以四个结果是跨模型的重复，不是互相独立的样本。"
        "Kimi 和 GPT-4o 是在路由器冻结、校准规则写好之后才跑的，是最干净的重复。",
        "- 9–19 分只针对三类度量题；按第一批全部题算是 4–6 分。",
        "- 大模型本身没有微调，但路由规则和每个模型的两项设置（面积系数、是否附清单）是用带参考答案的开发题定下的。",
        "",
        "## 复现",
        "",
        "在仓库根目录运行：",
        "",
        "```bash",
        "# 检查已提交的结果能否重现，不写任何文件",
        "python3 -B work/gpt4scene_smoke/results/router_scope_posthoc/scope.py",
        "# 把 JSON、本报告和摘要写进一个新目录",
        "python3 -B work/gpt4scene_smoke/results/router_scope_posthoc/scope.py --out local_runs/router_scope",
        "python3 -B -m pytest work/gpt4scene_smoke/results/router_scope_posthoc",
        "```",
        "",
        f"只读取已归档的题目清单和逐题分数，不需要本地参考表。各输入文件的 SHA256 写在脚本里。逐项数值见 [{NAME}.json]({NAME}.json)。",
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
    parser.add_argument("--out", help="write the outputs to this new or empty directory")
    args = parser.parse_args(argv)
    files = outputs(analyze())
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
