# 实验总索引

这里的 34 个结果目录均为只读档案。先看每行的入口文件，再进入实验目录查计划、输入、逐题结果和原始记录。模型简称、条件代号及常见文件类型见[实验约定](../../../docs/experiment_conventions.md)，对应的运行和分析代码见[代码地图](../README.md)。

阶段依次为 0 单题冒烟、1 同模型复核、2 ScanQA 基线与评分上限、3 ScanQA 改进与组件、4 VSI-Bench 组件、5 度量工具与路由器、6 跨模型重复与 GPT-4o。不同阶段的题目、输入和指标不同，分数不能跨阶段直接比较。

日期为 2026 年的本地运行、结果或报告日期。单题冒烟成功的原记录未保存具体日期，10 月 17 日的配对实验已复用该回答。按归档类型，有预注册文件记为“预注册确证”，离线方案或审计明确零新增调用记为“离线开发”，有独立试跑或计划文件并有调用记录记为“试跑”，其余记为“探索”。结果发布后用已封存回答比较解析规则的条目标为“事后描述性统计”。抽样清单或单项请求计划不单独作为试跑依据。各假设是否通过见结论栏。

| 阶段 | 日期 | 实验目录 | 问题 | 类型 | 模型 | 结论 | 入口文件 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 10-17 及以前 | [scanqa_scene0011_00_q0](scanqa_scene0011_00_q0/) | 单场景、单题的真实 API 冒烟测试 | 探索 | q3 | 流程跑通，不是 benchmark 结果 | [最终调用状态](scanqa_scene0011_00_q0/run_status.json)（无说明文件） |
| 1 | 10-17 | [paired10](paired10/) | 拼图 A 对拼图加 BEV 的 B（3 个场景、10 题） | 试跑 | q3 | A 4/10，B 3/10，探索性 | [配对得分与用量](paired10/comparison.json)（无说明文件） |
| 1 | 10-19 | [count_diagnostic12](count_diagnostic12/) | 计数条件、对象观察与事后诊断 | 试跑 | q3 | 3 道既有错题各跑 4 个条件。512 像素直接计数答对 1/3，其余三组均为 0/3；事后帧号规范化只用于诊断 | [逐题诊断对照](count_diagnostic12/comparison.json)（无说明文件） |
| 1 | 10-20 | [object_verify15](object_verify15/) | 逐个核验编号绑定的物体 | 试跑 | q3 | 未达标 | [FINDINGS.txt](object_verify15/FINDINGS.txt) |
| 1 | 10-20 | [protocol_revision_v2](protocol_revision_v2/) | 离线修订对象核验协议并制作人工复核材料 | 离线开发 | — | 协议与复核材料已完成；未进行人工标注，不能报告其效果 | [修订与交付记录](protocol_revision_v2/REVISION_STATUS.txt) |
| 1 | 10-23 | [keyframe20](keyframe20/) | 选关键帧、看清晰原图后复核 | 试跑 | q3 | 无效 | [FINDINGS.txt](keyframe20/FINDINGS.txt) |
| 1 | 10-24 | [evidence_integration20](evidence_integration20/) | 全局证据整合复核 | 试跑 | q3 | 无效，纠正 4 题也改错 4 题 | [FINDINGS.txt](evidence_integration20/FINDINGS.txt) |
| 1 | 10-24 | [modification_acceptance](modification_acceptance/) | 离线设计“何时接受修改”的规则 | 离线开发 | q3（历史回答） | 事后 9/20 对 7/20，待验证 | [FINDINGS.txt](modification_acceptance/FINDINGS.txt) |
| 1 | 10-31 | [fresh_validation40](fresh_validation40/) | 在新场景预注册验证上述规则 | 预注册确证 | q3 | 不支持，18/40 对 19/40 | [FINDINGS.txt](fresh_validation40/FINDINGS.txt) |
| 1 | 11-01 至 11-02 | [spatial40](spatial40/) | 复核在非计数空间题上是否有效 | 预注册确证 | q3 | 无效 | [FINDINGS.txt](spatial40/FINDINGS.txt) |
| 2 | 11-02 | [baseline_v1](baseline_v1/) | A（8 帧拼图）对 P（BEV + 32 帧分开输入） | 探索 | q3 | P 25.8% 对 A 22.2%，p = 0.036 | [最终 README](baseline_v1/resume_20261102_01/final/README.md)（顶层 README 是中断时的旧快照） |
| 2 | 11-02 | [improve_v1](improve_v1/) | few-shot 提示词加后处理 | 探索 | q3 | 27.0% 对 25.8%，不显著 | [README.md](improve_v1/README.md) |
| 2 | 11-02 | [analysis_v2](analysis_v2/) | 评分上限、去 BEV、16 帧、思考模式 | 预注册确证 | q3 | EM 已接近标注者一致率；去 BEV 和 16 帧不变差 | [README.md](analysis_v2/README.md) |
| 3 | 11-03 至 11-04 | [objlist_v1](objlist_v1/) | 加 3D 物体清单 | 预注册确证 | q3 | +0.2，不显著 | [README.md](objlist_v1/README.md) |
| 3 | 11-04 | [factors_v1](factors_v1/) | 编号 × BEV × 帧数 | 预注册确证 | q3 | 编号 0.0，BEV +0.1，4 帧 −3.7（p = 0.004） | [README.md](factors_v1/README.md) |
| 3 | 11-05 | [gpt4o_v1](gpt4o_v1/) | 在 GPT-4o 上复测编号 | 预注册确证 | GPT-4o | +0.8 / +1.0，不显著 | [README.md](gpt4o_v1/README.md) |
| 3 | 11-05 | [sparse_v1](sparse_v1/) | 稀疏编号、按题目选编号（两个模型） | 预注册确证 | GPT-4o、q3 | 8 项比较 Holm p 均为 1 | [README.md](sparse_v1/README.md) |
| 4 | 11-05 至 11-06 | [vsi_v1](vsi_v1/) | 编号 × BEV × 帧数，483 道去偏题 | 预注册确证 | q3 | 编号 +3.4（32 帧 +6.5）；BEV 无帮助；4 帧 −11.3 | [README.md](vsi_v1/README.md) |
| 4 | 11-07 至 11-08 | [vsi_v2](vsi_v2/) | 570 道新题确认，加原视频帧对照 | 预注册确证 | q3 | 有编号 − 原视频帧 +5.5，p = 0.001 | [README.md](vsi_v2/README.md) |
| 4 | 11-08 | [vsi_v3](vsi_v3/) | 换 qwen3.6-plus | 预注册确证 | q36 | 编号 −2.1，不显著 | [README.md](vsi_v3/README.md) |
| 4 | 11-08 | [vsi_objlist_v1](vsi_objlist_v1/) | 加 3D 物体清单（两个模型） | 预注册确证 | q3、q36 | −3.7 / −3.0，p = 0.044 | [README.md](vsi_objlist_v1/README.md) |
| 5 | 11-10 | [metric_tool_check_v1](metric_tool_check_v1/) | Mask3D 框算出的度量够不够准（离线） | 离线开发 | q3、q36（历史回答） | 唯一匹配时很准，覆盖率不足，不通过 | [README.md](metric_tool_check_v1/README.md) |
| 5 | 11-10 | [metric_tool_check_v2](metric_tool_check_v2/) | 改进类别对齐、合并重复实例（离线） | 离线开发 | q3、q36（历史回答） | 距离 +8.8，通过开发集判定 | [README.md](metric_tool_check_v2/README.md) |
| 5 | 11-10 | [vsi_metric_confirm_v1](vsi_metric_confirm_v1/) | 在 483 题场景上确证距离、面积工具 | 预注册确证 | q3、q36 | 六项均为正，Holm 后未确证 | [README.md](vsi_metric_confirm_v1/README.md) |
| 5 | 11-10 | [vsi_metric_confirm_v2](vsi_metric_confirm_v2/) | 在 40 个新场景上再确证 | 预注册确证 | q3、q36 | 距离 +0.1，失败；面积 +20.0（p = 0.065） | [README.md](vsi_metric_confirm_v2/README.md) |
| 5 | 11-10 | [offline_fusion_v1](offline_fusion_v1/) | 偏差校正、融合、模型辅助选实例（离线） | 离线开发 | q3、q36（历史回答） | 距离选实例 +18.7、面积校正加融合 +29.3（开发集） | [README.md](offline_fusion_v1/README.md) |
| 5 | 11-10 至 11-15 | [vsi_reason_pilot_v1](vsi_reason_pilot_v1/) | 思考模式、思考加清单、均匀抽帧、64 帧 | 试跑 | q36 | 只有“清单 × 推理”交互过门槛，其余无提升 | [README.md](vsi_reason_pilot_v1/README.md) |
| 5 | 11-15 | [routed_confirm_v1](routed_confirm_v1/) | 路由器 v1 在两批留出题上确证（qwen3.6-plus） | 预注册确证 | q36 | **通过**，+12.9 / +11.5 | [README.md](routed_confirm_v1/README.md) |
| 5 | 11-15 | [routed_confirm_q3_v1](routed_confirm_q3_v1/) | 换 qwen3-vl-plus 重复 | 预注册确证 | q3 | **通过**，+11.1 / +8.9 | [README.md](routed_confirm_q3_v1/README.md) |
| 5 | 11-15 | [router_ext_screen_v1](router_ext_screen_v1/) | 离线筛选扩展组件 | 离线开发 | q3、q36（历史回答） | 30 项比较中 4 项过开发门槛 | [README.md](router_ext_screen_v1/README.md) |
| 5 | 11-15 至 11-16 | [router_v2_confirm_v1](router_v2_confirm_v1/) | 确证相对距离工具和尺寸题选实例 | 预注册确证 | q3、q36 | 未确证，不采用 | [README.md](router_v2_confirm_v1/README.md) |
| 6 | 11-16 | [routed_confirm_kimi_v1](routed_confirm_kimi_v1/) | 路由器 v1 在 Kimi K2.5 上重复（数值题加一句格式要求，按空白分词解析） | 预注册确证 | Kimi K2.5 | 通过，+15.3 / +14.2 | [README.md](routed_confirm_kimi_v1/README.md) |
| 6 | 11-22 | [gpt4o_vsi_v1](gpt4o_vsi_v1/) | A：路由器 v1 在 GPT-4o 上重复；B：570 道开发题上的跨帧编号效应 | 预注册确证 | GPT-4o | A 通过，+16.0 / +18.7；B 为 −2.0 [−5.2, 1.3]，与预注册的正向预期不一致；官方解析器下为 −4.1，差异全部来自英文数词作答（事后描述性统计） | [README](gpt4o_vsi_v1/README.md) · [路由器 A](gpt4o_vsi_v1/REPORT_A.md) · [编号 B](gpt4o_vsi_v1/REPORT_B.md) · [作答格式事后统计](gpt4o_vsi_v1/POSTHOC_FORMAT.md) · [千问与 GPT-4o 英文数词对照（事后描述性统计）](qwen_posthoc_format/POSTHOC_FORMAT.md) |
| 6 | 11-22 | [qwen_posthoc_format](qwen_posthoc_format/) | 在同一批 570 道 VSI-Bench 题上，英文数词解析改变了多少编号效应？ | 事后描述性统计（离线） | q3、q36、GPT-4o | 两个千问模型没有用英文数词作答，换用解析器不影响编号效应（+5.49、−2.12 不变）；GPT-4o 的 2.11 分差距全部来自英文数词 | [作答格式对照报告](qwen_posthoc_format/POSTHOC_FORMAT.md) |
