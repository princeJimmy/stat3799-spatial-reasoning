"""Render the offline three-model comparison from the computed item summaries."""

MODELS = ("GPT-4o", "qwen3-vl-plus", "qwen3.6-plus-2026-04-02")
TASKS = {
    "object_counting": "计数",
    "object_abs_distance": "绝对距离",
    "object_size_estimation": "物体尺寸",
    "room_size_estimation": "房间面积",
}


def table(header, rows):
    lines = (header, ["---"] * len(header), *rows)
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def signed(value, digits=4):
    return f"{value:+.{digits}f}" if value else f"{0:.{digits}f}"


def render(result):
    models = result["models"]
    official = "official"
    extended = "extended"
    main_rows, format_rows, change_rows = [], [], []
    for name in MODELS:
        model = models[name]
        d = model["decomposition"]
        means = d["means"]
        main_rows.append([
            name, d["n"],
            f"{means['R'][official]:.4f}", f"{means['M'][official]:.4f}", signed(means["effect"][official]),
            f"{means['R'][extended]:.4f}", f"{means['M'][extended]:.4f}", signed(means["effect"][extended]),
            signed(means["effect"]["change"]), signed(d["english_effect_points"]), signed(d["other_effect_points"]),
        ])
        by_task_arm = {(r["task"], r["arm"]): r for r in model["formats"]}
        for task, label in TASKS.items():
            group = [name, label]
            for arm in ("R", "M"):
                c = by_task_arm[task, arm]
                group.extend([f"{c['english']}/{c['n']}（{c['english']/c['n']:.1%}）",
                              c["refusals"], c["other_unparseable"]])
            format_rows.append(group)
        change_rows.append([name, sum(r["english"] for r in model["formats"]),
                            d["changed_cells"], d["changed_questions"], d["paired_difference_changed_questions"],
                            model["invalid"]["R"], model["invalid"]["M"], model["truncated"]["R"], model["truncated"]["M"]])

    q3, q36 = (models[name]["decomposition"] for name in MODELS[1:])
    gpt = models["GPT-4o"]["decomposition"]
    return "\n\n".join([
        "# 跨帧编号效应对英文数词解析的敏感性",
        f"在同一批 570 道题上，扩展解析器下 qwen3-vl-plus 的编号效应为 {signed(q3['means']['effect'][extended], 2)} 分，"
        f"qwen3.6-plus 的编号效应为 {signed(q36['means']['effect'][extended], 2)} 分。"
        f"与官方解析器相比，英文数词对两项效应变化的贡献分别为 {signed(q3['english_effect_points'])} 和 "
        f"{signed(q36['english_effect_points'])} 分。在 GPT-4o 上，贡献为 {signed(gpt['english_effect_points'])} 分。",
        "## 三个模型的逐题配对结果",
        "R 代表原视频帧 R_G32，M 代表带编号帧 M_N_32。每组均按全部配对题取平均，每题等权，"
        "选择题用准确率，数值题用官方 MRA，均换算至 0–100 分。编号效应为 M−R，"
        "效应变化为扩展解析器的 M−R 减去官方解析器的 M−R。",
        table(["模型", "配对题数", "官方 R", "官方 M", "官方 M−R", "扩展 R", "扩展 M", "扩展 M−R",
               "效应变化", "英文数词贡献", "其他格式贡献"], main_rows),
        "## 四种数值题的回答格式",
        "英文数词列给出命中数、该条件下该题型的总题数及百分比。采用 GPT-4o 修订三的判定函数和词表，"
        "先识别拒答及无法解析的格式，再核对可解析回答的首词。其他无法解析数单列。",
        table(["模型", "题型", "R 英文数词 / 题数", "R 拒答", "R 其他无法解析", "M 英文数词 / 题数",
               "M 拒答", "M 其他无法解析"], format_rows),
        "## 哪些回答实际改变了得分",
        "一个回答格对应一道题在一个条件下的回答。同一题的两个条件均可能改变得分，且两组增量可能相互抵消。"
        "贡献按每个变分格在两种解析器间的得分变化累计，M 组取正、R 组取负，再按 570 道题换算为分数。",
        table(["模型", "英文数词格数", "变分格数", "至少一格变分的题数", "M−R 改变的题数",
               "R 两解析器均无法解析", "M 两解析器均无法解析", "R 截断", "M 截断"], change_rows),
        f"qwen3.6-plus 在 R 条件下有 {models[MODELS[2]]['invalid']['R']} 个回答、"
        f"在 M 条件下有 {models[MODELS[2]]['invalid']['M']} 个回答在两种解析器下都无法解析，均计零并保留在分母中。"
        "上表含选择题。截断按原记录单列，仍按实际回答文本评分。",
        "本次为原结果发布后的离线描述性分析。千问两模型沿用原实验提示词，GPT-4o 数值题多一句仅输出数字的要求。"
        "同一模型的两套解析器比较使用相同的原始回答。跨模型的格式差异也可能受提示词影响。"
        "原预注册结论继续采用各自发布时的解析方案。",
        "千问的 2,280 个回答均与各自请求回执的原文一致，官方解析重算的每一格均与原实验得分一致。"
        "三模型按题号、场景和题型配对。重算只提取这 570 个题号的参考答案。GPT-4o 一列复用已封存的 B 回答和已发布的事后统计。"
        " [vsi_v2 逐题结果](../vsi_v2/paired_scores.json) · [vsi_v3 逐题结果](../vsi_v3/paired_scores.json) · "
        "[GPT-4o 事后统计](../gpt4o_vsi_v1/POSTHOC_FORMAT.md) · [机器可读统计和输入哈希](POSTHOC_FORMAT.json)",
    ]) + "\n"
