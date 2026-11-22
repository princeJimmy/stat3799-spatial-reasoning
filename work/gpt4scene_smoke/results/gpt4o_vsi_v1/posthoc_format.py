"""Describe number-word usage and compare scores already assigned by the two parsers."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import gpt4o_vsi_v1_word_parser as revision_3
from posthoc_decomposition import decompose


INPUTS = {
    "predictions_A.json": "127cf6c32197d5850539d54453941c2d8007cedf2085e7002f0fb73806100fb7",
    "scores_A.json": "842a0cc644ef962f2835b7b099132ecb62a4765a0152ac72edfd2e05346eff54",
    "predictions_B.json": "351d9e69eaa0166a59ade6e9fb51824de2386a728d4078c4ed8e85fbed148cb3",
    "scores_B.json": "4c614a0ceddc267b97d7b740cd19941158c3f6e8cdfadf679f245dce6f868b24",
}
TASKS = {
    "object_counting": "计数", "object_abs_distance": "绝对距离",
    "object_size_estimation": "物体尺寸", "room_size_estimation": "房间面积",
}
CONDITIONS = {
    ("h1", "R"): "R_G32", ("h1", "RL"): "R_G32+L",
    ("h2", "R"): "R_U32", ("h2", "RL"): "R_U32+L",
    ("dev", "R"): "R_G32", ("dev", "M"): "M_N_32",
}
SETS = {"h1": "A 第一批", "h2": "A 第二批", "dev": "B"}
NOTICE = "本统计在 B 结果公布后计算，非预注册，不改变任何预注册结论。主分析仍以扩展解析器下的 −2.00 [−5.21, 1.30] 分为准。"


def classify(row):
    if row["status"] == "transport_failure":
        return "transport_failure"
    if row["status"] != "ok":
        raise ValueError(f"Unexpected status {row['status']}")
    answer = row["answer"]
    result = revision_3.inspect_answer({"answer": answer, "refusal": row["refused"]}, row["question_type"])
    if result["category"] == "refusal":
        return "refusal"
    if result["category"] != "ok":
        return "other_unparseable"
    first = answer.strip().split(maxsplit=1)[0].rstrip(".").lower()
    return "english" if first in revision_3._WORDS else "other_parsed"


def analyze():
    contents = {}
    for name, expected in INPUTS.items():
        data = (HERE / name).read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Input digest mismatch: {name}")
        contents[name] = json.loads(data)
    groups = defaultdict(Counter)
    english_b = set()
    for stage in ("A", "B"):
        name = f"predictions_{stage}.json"
        if contents[f"scores_{stage}.json"]["prediction_sha256"] != INPUTS[name]:
            raise ValueError(f"Scores not paired to {name}")
        for row in contents[name]["rows"]:
            task = row["question_type"]
            if task not in TASKS:
                continue
            label = classify(row)
            if (label in ("english", "other_parsed")) != (row["parsed"]["numeric"] is not None):
                raise ValueError(f"Classification disagrees with sealed parse: {row['cell_id']}")
            groups[row["split"], row["arm"], task][label] += 1
            if stage == "B" and label == "english":
                english_b.add((row["qid"], row["arm"]))
    formats = []
    for (split, arm), condition in CONDITIONS.items():
        for task in TASKS:
            counts = groups.get((split, arm, task))
            if counts:
                n = sum(counts.values())
                formats.append(dict(split=split, condition=condition, task=task, n=n,
                                    english=counts["english"], english_fraction=counts["english"]/n,
                                    refusals=counts["refusal"], other_unparseable=counts["other_unparseable"],
                                    other_parsed=counts["other_parsed"], transport_failures=counts["transport_failure"]))
    breakdown = decompose(contents["predictions_B.json"]["rows"], contents["scores_B.json"]["by_parser"], english_b)
    return {"posthoc": True, "input_sha256": INPUTS, "format_counts": formats, "b_decomposition": breakdown}


def table(header, rows):
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in
                     (header, ["---"] * len(header), *rows))


def b_table(result):
    cells = {(r["task"], r["condition"]): r for r in result["format_counts"] if r["split"] == "dev"}
    rows = []
    for task, label in TASKS.items():
        row = [label]
        for condition in ("R_G32", "M_N_32"):
            r = cells[task, condition]
            row.extend([f"{r['english']}/{r['n']}（{r['english_fraction']:.1%}）", r["refusals"], r["other_unparseable"]])
        rows.append(row)
    return table(["B 数值题型", "原帧英文数词", "原帧拒答", "原帧其他无法解析",
                  "编号帧英文数词", "编号帧拒答", "编号帧其他无法解析"], rows)


def readme_section(result):
    b = result["b_decomposition"]
    delta = b["means"]["effect"]
    attribution = ("全部来自英文数词作答" if not b["changed_non_english_cells"] else
                   f"其中 {b['changed_non_english_cells']} 格来自其他回答")
    return "\n\n".join([
        "## 事后描述性统计：编号与作答格式",
        b_table(result),
        f"两种解析器在 {b['changed_questions']} 道题的 {b['changed_cells']} 个回答格上给分不同，"
        f"{attribution}，解释了编号效应从 {delta['official']:.2f} 分变为 {delta['extended']:.2f} 分"
        f"的差距（英文数词 {b['english_effect_points']:+.4f} 分，其他回答 {b['other_effect_points']:.4f} 分）。",
        NOTICE + " [完整统计与逐题分解](POSTHOC_FORMAT.md)",
    ]) + "\n"


def report(result):
    b = result["b_decomposition"]
    means = b["means"]
    a_rows = [[SETS[r["split"]], r["condition"], TASKS[r["task"]], r["n"], r["english"],
               f"{r['english_fraction']:.1%}", r["refusals"], r["other_unparseable"]]
              for r in result["format_counts"] if r["split"] != "dev"]
    changed = []
    for group in b["groups"]:
        if group["changed_cells"]:
            arm = CONDITIONS["dev", group["arm"]]
            changed.append([arm, TASKS[group["question_type"]], group["changed_cells"],
                            f"{group['score_gain_sum']:+.1f}", f"{group['effect_change_points']:+.4f}",
                            ", ".join(map(str, group["qids"]))])
    mean_rows = []
    for key, label in (("R", "原帧 R_G32"), ("M", "编号帧 M_N_32"), ("effect", "编号效应 M−R")):
        m = means[key]
        mean_rows.append([label, f"{m['official']:.4f}", f"{m['extended']:.4f}", f"{m['change']:+.4f}"])
    return "\n\n".join([
        "# GPT-4o 跨帧编号与英文数词作答",
        NOTICE,
        "## A 与 B 的数值回答",
        "每题在每个实际运行的条件下计一次，比例的分母为该题集、条件和题型的全部题。"
        "先用修订三的判定函数识别拒答、范围、多词数字和其他无法解析。可解析回答去除首尾空白，"
        "取第一个空白分隔词，去末尾句点并转小写，命中修订三数词表即计为英文数词。"
        "各组均取得全部回答。A 仅列出实际运行过的组合，两批附清单条件都只运行尺寸题，第二批没有计数题。",
        table(["题集", "条件", "数值题型", "题数", "英文数词", "比例", "拒答", "其他无法解析"], a_rows),
        b_table(result),
        "## B 的逐题得分分解",
        f"两组各有 {b['n']} 题。以下均分按全部配对题计算，包含选择题，以及按原规则计零的拒答。"
        "同一道题、同一条件的两种分数均取自已封存的评分结果。",
        table(["条件或对比", "官方解析器（0–100）", "扩展解析器（0–100）", "扩展减官方（分）"], mean_rows),
        f"{b['changed_questions']} 道不同的题共有 {b['changed_cells']} 个回答格改变得分，"
        f"其中 {b['both_conditions_changed']} 道题的两个条件都变分，{b['both_changed_cancelled_questions']} 道题的两组变化等量抵消。"
        f"逐题的编号效应 M−R 在 {b['paired_difference_changed_questions']} 道题上改变。",
        "下表累计加分使用逐格原始得分（0–1）。每行对编号效应的贡献等于累计加分乘 100 再除以 570，原帧组取负号。",
        table(["条件", "题型", "变分格数", "累计加分", "对效应的贡献（分）", "题目 ID"], changed),
        f"英文数词回答对解析器间效应差的贡献为 {b['english_effect_points']:+.4f} 分，其他回答的贡献为 "
        f"{b['other_effect_points']:.4f} 分，分解残差为 {abs(b['residual_points']):.4f} 分。"
        f"另有 {b['unchanged_english_cells']} 个英文数词回答在两种解析器下得分相同。"
        "能解析出数值并不保证获得 MRA 分数。",
        "[逐格官方与扩展得分、题号及输入文件 SHA256](POSTHOC_FORMAT.json) · [报告与 JSON 的 SHA256](POSTHOC_FORMAT.sha256)",
    ]) + "\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--readme-section", action="store_true", help="print the README section only")
    args = cli.parse_args()
    result = analyze()
    if args.readme_section:
        print(readme_section(result), end="")
        return
    files = {"POSTHOC_FORMAT.md": report(result),
             "POSTHOC_FORMAT.json": json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"}
    checksums = []
    for name, content in files.items():
        payload = content.encode("utf-8")
        (HERE / name).write_bytes(payload)
        checksums.append(f"{sha256(payload).hexdigest()}  {name}")
    (HERE / "POSTHOC_FORMAT.sha256").write_text("\n".join(checksums) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
