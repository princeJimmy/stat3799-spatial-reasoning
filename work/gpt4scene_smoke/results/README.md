# 实验总索引

`results/` 下的 38 个目录都是只读档案，每个实验或事后分析占一个目录。每行最后一栏是入口文件，建议先看它，再进目录查计划、输入、逐题结果和原始记录。模型简称、条件代号和常见文件类型的含义见[实验代号与读表约定](../../../docs/experiment_conventions.md)，对应的代码见[代码地图](../README.md)。

**阶段**：0 单题冒烟测试，1 同模型复核，2 ScanQA 基线与评分上限，3 ScanQA 改进与组件分析，4 VSI-Bench 组件分析，5 度量工具与路由器，6 跨模型重复与 GPT-4o。不同阶段的题目、输入和指标都不一样，分数不能跨阶段比较。

**日期**都在 2026 年，指本地运行、出结果或写报告的日期。单题冒烟测试的原始记录没有留下具体日期；10 月 17 日的配对实验复用了它的回答，所以它不晚于那一天。

**类型**按目录里留下的文件判断：

- 有预注册文件的，记为"预注册确证"；
- 方案或审计写明没有新增模型调用的，记为"离线开发"；
- 有单独的试跑或计划文件、也有调用记录的，记为"试跑"；只有抽样清单或单个请求计划的不算；
- 结果公布后，只用已封存的回答做离线比较的，记为"事后描述性统计"；
- 其余记为"探索"。

各项假设是否通过，见"结论"一栏。

| 阶段 | 日期 | 实验目录 | 问题 | 类型 | 模型 | 结论 | 入口文件 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 10-17 及以前 | [scanqa_scene0011_00_q0](scanqa_scene0011_00_q0/) | 单场景、单题的真实 API 冒烟测试 | 探索 | q3 | 流程跑通，不是 benchmark 结果 | [最终调用状态](scanqa_scene0011_00_q0/run_status.json)（无说明文件） |
| 1 | 10-17 | [paired10](paired10/) | 8 帧拼图（A）对拼图加 BEV（B），3 个场景 10 题 | 试跑 | q3 | A 4/10，B 3/10，仅供探索 | [配对得分与用量](paired10/comparison.json)（无说明文件） |
| 1 | 10-19 | [count_diagnostic12](count_diagnostic12/) | 计数条件、对象观察与事后诊断 | 试跑 | q3 | 3 道原本答错的计数题各跑 4 个条件：512 像素直接计数答对 1/3，其余三组都是 0/3。事后的帧号规范化只用于诊断 | [逐题诊断对照](count_diagnostic12/comparison.json)（无说明文件） |
| 1 | 10-20 | [object_verify15](object_verify15/) | 逐个核验编号对应的物体 | 试跑 | q3 | 核验模块未达到验收目标 | [FINDINGS.txt](object_verify15/FINDINGS.txt) |
| 1 | 10-20 | [protocol_revision_v2](protocol_revision_v2/) | 离线修订物体核验协议，并制作人工复核材料 | 离线开发 | — | 协议和复核材料已完成；没有做人工标注，无法报告其效果 | [修订与交付记录](protocol_revision_v2/REVISION_STATUS.txt) |
| 1 | 10-23 | [keyframe20](keyframe20/) | 挑选关键帧，看清晰原图后复核 | 试跑 | q3 | 无效：初答 7/20，复核后 6/20 | [FINDINGS.txt](keyframe20/FINDINGS.txt) |
| 1 | 10-24 | [evidence_integration20](evidence_integration20/) | 整合全局证据后复核 | 试跑 | q3 | 无效：改对 4 题，也改错 4 题 | [FINDINGS.txt](evidence_integration20/FINDINGS.txt) |
| 1 | 10-24 | [modification_acceptance](modification_acceptance/) | 离线设计“何时接受修改”的规则 | 离线开发 | q3（历史回答） | 事后回放 9/20 对 7/20，有待新场景验证 | [FINDINGS.txt](modification_acceptance/FINDINGS.txt) |
| 1 | 10-31 | [fresh_validation40](fresh_validation40/) | 在 20 个新场景上预注册验证这条规则 | 预注册确证 | q3 | 不成立：18/40，不如保留初答的 19/40 | [FINDINGS.txt](fresh_validation40/FINDINGS.txt) |
| 1 | 11-01 至 11-02 | [spatial40](spatial40/) | 复核对非计数的空间题是否有效 | 预注册确证 | q3 | 无效 | [FINDINGS.txt](spatial40/FINDINGS.txt) |
| 2 | 11-02 | [baseline_v1](baseline_v1/) | A（8 帧拼图）对 P（BEV + 32 帧分开输入） | 探索 | q3 | P 25.8% 对 A 22.2%，p = 0.036 | [最终 README](baseline_v1/resume_20261102_01/final/README.md)（目录顶层的 README 是中断时的旧快照） |
| 2 | 11-02 | [improve_v1](improve_v1/) | few-shot 提示词加后处理 | 探索 | q3 | 27.0% 对 25.8%，不显著 | [README.md](improve_v1/README.md) |
| 2 | 11-02 | [analysis_v2](analysis_v2/) | 评分上限、去 BEV、16 帧、思考模式 | 预注册确证 | q3 | EM 已接近两位标注者之间的一致率；去掉 BEV、改用 16 帧都没有变差 | [README.md](analysis_v2/README.md) |
| 3 | 11-03 至 11-04 | [objlist_v1](objlist_v1/) | 加入 3D 物体清单 | 预注册确证 | q3 | +0.2，不显著 | [README.md](objlist_v1/README.md) |
| 3 | 11-04 | [factors_v1](factors_v1/) | 编号 × BEV × 帧数 | 预注册确证 | q3 | 编号 0.0，BEV +0.1，4 帧比 32 帧 −3.7（p = 0.004） | [README.md](factors_v1/README.md) |
| 3 | 11-05 | [gpt4o_v1](gpt4o_v1/) | 在 GPT-4o 上复测编号 | 预注册确证 | GPT-4o | +0.8 / +1.0，不显著 | [README.md](gpt4o_v1/README.md) |
| 3 | 11-05 | [sparse_v1](sparse_v1/) | 稀疏编号、按题目选编号（两个模型） | 预注册确证 | GPT-4o、q3 | 8 项比较的 Holm p 全部为 1 | [README.md](sparse_v1/README.md) |
| 4 | 11-05 至 11-06 | [vsi_v1](vsi_v1/) | 编号 × BEV × 帧数，483 道去偏题 | 预注册确证 | q3 | 编号 +3.4（32 帧时 +6.5）；BEV 没有帮助；4 帧比 32 帧 −11.3 | [README.md](vsi_v1/README.md) |
| 4 | 11-07 至 11-08 | [vsi_v2](vsi_v2/) | 用 570 道新题再确认，并加原视频帧作对照 | 预注册确证 | q3 | 编号帧比原视频帧 +5.5，p = 0.001 | [README.md](vsi_v2/README.md) |
| 4 | 11-08 | [vsi_v3](vsi_v3/) | 换成 qwen3.6-plus 重复 | 预注册确证 | q36 | 编号 −2.1，不显著 | [README.md](vsi_v3/README.md) |
| 4 | 11-08 | [vsi_objlist_v1](vsi_objlist_v1/) | 加入 3D 物体清单（两个模型） | 预注册确证 | q3、q36 | −3.7 / −3.0，p = 0.044 | [README.md](vsi_objlist_v1/README.md) |
| 5 | 11-10 | [metric_tool_check_v1](metric_tool_check_v1/) | Mask3D 框算出的度量够不够准（离线） | 离线开发 | q3、q36（历史回答） | 只匹配到一个实例时很准，但能覆盖的题太少，未通过 | [README.md](metric_tool_check_v1/README.md) |
| 5 | 11-10 | [metric_tool_check_v2](metric_tool_check_v2/) | 改进类别对齐、合并重复实例（离线） | 离线开发 | q3、q36（历史回答） | 距离 +8.8，通过开发集门槛 | [README.md](metric_tool_check_v2/README.md) |
| 5 | 11-10 | [vsi_metric_confirm_v1](vsi_metric_confirm_v1/) | 在 483 题的场景上确证距离和面积工具 | 预注册确证 | q3、q36 | 六项都为正，Holm 校正后都不显著 | [README.md](vsi_metric_confirm_v1/README.md) |
| 5 | 11-10 | [vsi_metric_confirm_v2](vsi_metric_confirm_v2/) | 在 40 个新场景上再确证 | 预注册确证 | q3、q36 | 距离 +0.1，失败；面积 +20.0（p = 0.065），未达显著 | [README.md](vsi_metric_confirm_v2/README.md) |
| 5 | 11-10 | [offline_fusion_v1](offline_fusion_v1/) | 偏差校正、融合、模型辅助选实例（离线） | 离线开发 | q3、q36（历史回答） | 开发集上：距离选候选 +18.7，面积校正加融合 +29.3 | [README.md](offline_fusion_v1/README.md) |
| 5 | 11-10 至 11-15 | [vsi_reason_pilot_v1](vsi_reason_pilot_v1/) | 思考模式、思考加清单、均匀抽帧、64 帧 | 试跑 | q36 | 只有"清单 × 思考"的交互过了门槛，其余都没有提升 | [README.md](vsi_reason_pilot_v1/README.md) |
| 5 | 11-15 | [routed_confirm_v1](routed_confirm_v1/) | 路由器 v1 在两批留出题上确证（qwen3.6-plus） | 预注册确证 | q36 | **通过**，+12.9 / +11.5 | [README.md](routed_confirm_v1/README.md) |
| 5 | 11-15 | [routed_confirm_q3_v1](routed_confirm_q3_v1/) | 换成 qwen3-vl-plus 重复 | 预注册确证 | q3 | **通过**，+11.1 / +8.9 | [README.md](routed_confirm_q3_v1/README.md) |
| 5 | 11-15 | [router_ext_screen_v1](router_ext_screen_v1/) | 离线筛选扩展组件 | 离线开发 | q3、q36（历史回答） | 30 项比较中有 4 项过了开发门槛 | [README.md](router_ext_screen_v1/README.md) |
| 5 | 11-15 至 11-16 | [router_v2_confirm_v1](router_v2_confirm_v1/) | 确证相对距离工具和尺寸题选实例 | 预注册确证 | q3、q36 | 未获确证，不采用 | [README.md](router_v2_confirm_v1/README.md) |
| 6 | 11-16 | [routed_confirm_kimi_v1](routed_confirm_kimi_v1/) | 路由器 v1 在 Kimi K2.5 上重复（数值题加一句格式要求，按空白分词解析） | 预注册确证 | Kimi K2.5 | **通过**，+15.3 / +14.2 | [README.md](routed_confirm_kimi_v1/README.md) |
| 6 | 11-22 | [gpt4o_vsi_v1](gpt4o_vsi_v1/) | A：路由器 v1 在 GPT-4o 上重复；B：570 道开发题上的跨帧编号效应 | 预注册确证 | GPT-4o | A **通过**，+16.0 / +18.7。B 为 −2.0 [−5.2, 1.3]，与预注册的正向预期不符；官方解析器下为 −4.1，差距全部来自英文数词作答（事后描述性统计） | [README](gpt4o_vsi_v1/README.md) · [路由器 A](gpt4o_vsi_v1/REPORT_A.md) · [编号 B](gpt4o_vsi_v1/REPORT_B.md) · [作答格式事后统计](gpt4o_vsi_v1/POSTHOC_FORMAT.md) · [千问与 GPT-4o 英文数词对照（事后描述性统计）](qwen_posthoc_format/POSTHOC_FORMAT.md) |
| 6 | 11-22 | [qwen_posthoc_format](qwen_posthoc_format/) | 同一批 570 道 VSI-Bench 题上，换用英文数词解析，编号效应会变多少 | 事后描述性统计（离线） | q3、q36、GPT-4o | 两个千问模型没有用英文数词作答，换用解析器不影响编号效应（+5.49、−2.12 不变）；GPT-4o 的 2.11 分差距全部来自英文数词 | [作答格式对照报告](qwen_posthoc_format/POSTHOC_FORMAT.md) |
| 6 | 11-26 | [area_posthoc_hull](area_posthoc_hull/) | 面积题只用开发集校准后的凸包、不调用模型，和四个模型的路由器比如何 | 事后描述性统计（离线） | q3、q36、Kimi、GPT-4o（历史回答） | 凸包其实偏大（开发集 13/14，两批 26/30、29/30）。校准凸包两批得 86.67 / 88.33，四个模型的路由器为 63.67–82.67 / 66.00–81.00，8 个点估计都偏向校准凸包；在开发集上按场景留一，校准凸包 85.71，也高于 B2 的 77.14 / 82.14 | [面积事后对照](area_posthoc_hull/POSTHOC_AREA.md) |
| 6 | 11-26 | [area_posthoc_revsi](area_posthoc_revsi/) | 换用 ReVSI 人工复核的房间面积，路由器和校准凸包的结论还成立吗 | 事后描述性统计（离线） | q3、q36、Kimi、GPT-4o（历史回答） | 能按同一次扫描核对的 28 题（19 + 9）上，路由器对只看图依然大幅提升（合并 +19.1 到 +32.1）；校准凸包对路由器的优势缩小，q3、q36、GPT-4o 的区间含 0；随参考值翻转方向的只有 4/112 | [ReVSI 复核](area_posthoc_revsi/POSTHOC_REVSI.md) |
| 6 | 11-26 | [router_scope_posthoc](router_scope_posthoc/) | 两批留出题和开发集有多独立；9–19 分的分母；清单规则改动的影响 | 事后描述性统计（离线） | q3、q36、Kimi、GPT-4o（历史回答） | 第一批 42 个度量题场景中 41 个也在开发集，第二批 40 个场景都没见过；按第一批全部 483 题算涨 4.22–6.09 分；q3 按后来的规则不会附清单，去掉后主结果 +10.27 / +8.76（原为 +11.09 / +8.86） | [范围核对](router_scope_posthoc/POSTHOC_SCOPE.md) |
| 6 | 11-26 | [distance_posthoc_constant](distance_posthoc_constant/) | 多候选距离题里，模型的逐题估计比一个常数好多少 | 事后描述性统计（离线） | q3、q36、Kimi、GPT-4o（历史回答） | 用开发集中位数 1.9 米代替模型估计：两批合并，模型估计多得 q3 +11.46、q36 +14.34、GPT-4o +7.95，Kimi +2.47（区间含 0）；程序按数值挑候选，没有核对物体 | [距离对照](distance_posthoc_constant/POSTHOC_DISTANCE.md) |
