# 实验代号与读表约定

从[实验总索引](../work/gpt4scene_smoke/results/README.md)进入单项实验。读一个差值前，先确定题集、比较的两个条件、得分的分母。模型名称、输入代号和路由组件分属不同层次，例如 `q36_RL` 表示 q36 在原视频帧附清单条件下的回答。

## 模型和生成设置

| 报告简称 | 请求中的模型名 | 依据与例外 |
| --- | --- | --- |
| q3 | `qwen3-vl-plus` | 北京地域的 API 别名。千问常规看图条件使用 `temperature=0`、`top_p=1`、`enable_thinking=false`、`max_tokens=256`。[配置 P](../work/gpt4scene_smoke/results/baseline_v1/config_P.md) |
| q36 | `qwen3.6-plus-2026-04-02` | 带日期的版本。与 q3 在物体清单对照中共用上述采样和输出设置。[双模型预注册](../work/gpt4scene_smoke/results/vsi_objlist_v1/PREREGISTRATION.md) |
| Kimi | `kimi-k2.5` | 该轮关闭思考，采样参数为 0 和 1，输出上限 256。修订后的数值提示多一句仅输出数字的要求。[预注册](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PREREGISTRATION.md) · [修订](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/AMENDMENT.md) |
| GPT-4o | `gpt-4o-2024-08-06` | 固定快照。请求含 `temperature=0`、`top_p=1`、`max_tokens=256`、`seed=0`，图像使用 `detail="high"`，省略 `enable_thinking`。VSI 数值提示和解析协议以修订后的记录为准。[请求构造](../work/gpt4scene_smoke/gpt4o_vsi_v1_inputs.py) · [A 报告](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/REPORT_A.md) |

思考本身是实验因素时，查看该条件的单独设置。例如 q36 思考试跑的 TH 和 THL 启用思考，`max_tokens=4096`，仅从最终回答解析答案。同轮关闭思考的 U32、U64 上限为 256。[思考试跑计划](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/PLAN.md)

## 题集与分母

| 名称 | 题目及实际扫描数 | 用途与来源 |
| --- | --- | --- |
| ScanQA val 测试 / 开发 | 测试 500 题、47 个场景。开发 200 题、23 个场景。 | 测试是 baseline_v1 固定的验证集子集。improve_v1 开发场景与测试场景互斥。[测试抽样](../work/gpt4scene_smoke/results/baseline_v1/sampling_summary.md) · [开发集](../work/gpt4scene_smoke/results/improve_v1/README.md) |
| VSI-A | 正式 483 题、46 个 ScanNet 扫描。 | vsi_v1 的 debiased 配置中，完整输入覆盖 493 题，留出 10 题试跑。[覆盖清单](../work/gpt4scene_smoke/results/vsi_v1/FEASIBILITY.md) · [正式与试跑题号](../work/gpt4scene_smoke/results/vsi_v1/selection.json) |
| VSI-B，后续常记为 dev | 正式 570 题、45 个扫描。 | vsi_v2 从相同场景池的 full 配置排除 VSI-A 全部 493 题后有 580 道新题，其中 10 道用于试跑。这 570 道后来作为路由器开发集。[选题报告](../work/gpt4scene_smoke/results/vsi_v2/SELECTION.md) · [开发集声明](../work/gpt4scene_smoke/results/metric_tool_check_v2/DEV_SET_DECLARATION.md) |
| 第一批留出 h1 | 184 题、42 个扫描。绝对距离 85、房间面积 30、物体尺寸 69。 | 来自 VSI-A 的三类度量题，看图基线 R_G32。另列的 483 题成绩是 VSI-A 全题型的基线。[两批逐题名单](../work/gpt4scene_smoke/results/routed_confirm_v1/selection.json) · [GPT-4o 预注册](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/PREREGISTRATION.md) |
| 第二批留出 h2 | 202 题、40 个新扫描。绝对距离 96、房间面积 30、物体尺寸 76。 | 看图基线 R_U32。较早的度量工具确证只取距离与面积，实际涉及 126 题、38 个扫描。场景按完整扫描 ID 区分。[路由器题集](../work/gpt4scene_smoke/results/routed_confirm_q3_v1/PREREGISTRATION.md) · [新场景选题](../work/gpt4scene_smoke/results/vsi_metric_confirm_v2/SELECTION.md) |

## 图像与提示条件

| 实验、代号 | 输入 |
| --- | --- |
| ScanQA baseline_v1 的 A、P | A 将 8 张带编号帧排成一张拼图，每格 256 像素、4 列，无 BEV。P 先放一张 BEV 鸟瞰图，再按公开选帧顺序放 32 帧，共 33 张单独图像，长边 512 像素。[A 配置](../work/gpt4scene_smoke/results/baseline_v1/config_A.json) · [P 配置](../work/gpt4scene_smoke/results/baseline_v1/config_P.md) |
| factors_v1、vsi_v1 的 M / U、B / N、4 / 8 / 32 | 第一位 M 表示保留跨帧一致的红色实例编号，U 表示从已标记帧修图去除编号。第二位 B 表示附 BEV，N 表示无 BEV。末尾数字只数帧，例如 M_B_32 有 32 帧外加一张 BEV，M_N_32 有 32 张带编号帧。U 条件均无 BEV。[因素设计表](../work/gpt4scene_smoke/results/factors_v1/PREREGISTRATION.md) · [VSI 条件表](../work/gpt4scene_smoke/results/vsi_v1/PREREGISTRATION.md) |
| vsi_v2 的 R_G32、R_U32 | 二者均使用从未画过编号的原视频帧。G32 取与 GPT4Scene 所选时刻对齐的 32 帧，U32 在全视频上均匀取 32 帧。与经过修图的 U_N_32 分列比较。[对齐报告](../work/gpt4scene_smoke/results/vsi_v2/FRAME_MATCH.md) · [输入实现](../work/gpt4scene_smoke/vsi_v2_inputs.py) |
| vsi_v1 / v2 的 T_0 | 只给题目及相同回答指令，选择题还给选项。图像列表为空，无 BEV、无物体清单。[v1 输入](../work/gpt4scene_smoke/vsi_v1_inputs.py) · [v2 输入](../work/gpt4scene_smoke/vsi_v2_inputs.py) |
| vsi_objlist_v1 的 +L、RL、ML、TL | L 表示题目前附 Mask3D 预测的实例 ID、类别、三维中心和尺寸。R+L（RL）给 R_G32 原帧，M+L（ML）给 M_N_32 编号帧，T+L（TL）给清单和题目、无图。标题根据图上是否画有 ID 调整。后续路由器也将清单附在 h2 的 R_U32 前。[清单预注册](../work/gpt4scene_smoke/results/vsi_objlist_v1/PREREGISTRATION.md) · [路由器两批输入](../work/gpt4scene_smoke/results/routed_confirm_q3_v1/PREREGISTRATION.md) |
| vsi_reason_pilot_v1 的 U32、U64、TH、TH+L | U32、U64 的 U 指均匀抽取原视频帧。TH 用 R_G32 开启思考，TH+L（代码 THL）用同样的帧加清单开启思考。修订后 U 条件各评 265 题，思考条件各评其分层子集 100 题。[条件与输入](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/PLAN.md) · [修订记录](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/AMENDMENT.md) |

## 工具与路由组件

| 代号与定义实验 | 如何得到答案 |
| --- | --- |
| V_unique，metric_tool_check_v2 | 用精确、同义词、中心词顺序匹配问题类别。同类候选框体积相交或中心相距小于 0.5 米时连边，合并每个连通分量。每个所需类别恰有一个分量才覆盖，距离两端共享原始实例时回退。混合答案用可用工具值，其余用模型原答。[定义及冻结同义词表](../work/gpt4scene_smoke/results/metric_tool_check_v2/PLAN.md) |
| B1、B2，offline_fusion_v1 | 在工具覆盖的题上，B1 取工具值和模型估计的几何平均，B2 先按模型及题型校正模型估计，再与工具值取几何平均。路由器 v1 面积题采用 B2，工具值为物体框水平投影的凸包面积。系数在开发集拟合。[融合计划](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md) · [路由器预注册](../work/gpt4scene_smoke/results/routed_confirm_v1/PREREGISTRATION.md) |
| 距离 C1、C2、C3，offline_fusion_v1 | 唯一覆盖时直接取工具值。两个类别有多种匹配时，枚举分量间最近框距。C1 取对数尺度上与模型估计最接近的距离。C2 仅在候选与模型估计之比位于 [0.5, 2] 时采纳，C3 在同一门槛内取二者的几何平均。未满足回退条件时的零值、平局等细节见[方法 C](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md)。 |
| 相对距离 A_min、尺寸 C3，router_ext_screen_v1 → router_v2_confirm_v1 | A_min 对每个选项求其所有匹配框与目标框之间的最小距离，选唯一最近的选项，未覆盖时回退看图。尺寸 C3 取各分量的框最长边作候选，以对数距离挑最近候选，只有候选/模型估计在 [0.5, 2] 内才取几何平均。这里 C3 的单位和候选均为**尺寸**，上一行 C3 使用**距离**。[开发筛选定义](../work/gpt4scene_smoke/results/router_ext_screen_v1/PLAN.md) · [扩展确证](../work/gpt4scene_smoke/results/router_v2_confirm_v1/PREREGISTRATION.md) |

## 指标与统计

- **ScanQA** 有多个口径。baseline_v1 并列报告严格 EM、上游官方 EM@1、refined EM，也报告 ROUGE-L、CIDEr 等语言指标。factors_v1 以严格 EM 为主。analysis_v2 额外让预测和参考经过同样清洗，再计算一版 EM@1。引用数字时连同指标名一起写。[最终基线](../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md) · [因素主指标](../work/gpt4scene_smoke/results/factors_v1/PREREGISTRATION.md) · [清洗定义](../work/gpt4scene_smoke/results/analysis_v2/preregistration.md)
- **VSI-Bench** 选择题按选项字母准确率，数值题按 MRA。对每个阈值 0.50、0.55、…、0.95，检查相对误差是否小于等于 1 减阈值，取十次判断的均值。逐题平均对每题等权，官方汇总先求各任务均分并合并方向子类，再对任务等权平均。结果表常把 0–1 乘以 100 显示。[官方评分实现与上游版本](../work/gpt4scene_smoke/vsi_v1_scoring.py) · [逐题主指标](../work/gpt4scene_smoke/results/vsi_v2/PREREGISTRATION.md)
- **路由器确证** 在同一题上计算路由器减看图基线。逐题配对 bootstrap 1,000 次，seed 0，取百分位 95% 区间。双侧符号翻转置换 10,000 次，seed 0。场景聚类区间按完整扫描重采样，保留扫描内的题。每批在该批的确证假设内做 Holm 校正。两批之间用逆方差加权作固定效应合并，确证判断仍按批内结果。读其他实验时须看各自方案，例如 ScanQA 基线的配对比较使用 McNemar。[路由器检验和合并](../work/gpt4scene_smoke/results/routed_confirm_v1/PREREGISTRATION.md) · [基线配对检验](../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md)

## 归档文件怎么查

| 要查的内容 | 常见文件与实例 |
| --- | --- |
| 问题、方法、规则冻结时间 | `PREREGISTRATION*` 记录正式实验开始前的方案。部分模型先完成兼容性探测和开发校准，之后才冻结留出集预注册。`PLAN*` 同时用于离线开发和付费探索，`DEV_SET_DECLARATION*` 明确开发集及隔离范围。[Kimi 预注册](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PREREGISTRATION.md) · [离线计划](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md) · [开发集声明](../work/gpt4scene_smoke/results/offline_fusion_v1/DEV_SET_DECLARATION.md) |
| 试跑、校准、历史使用 | `PILOT*` 记解析检查及估价，`CALIBRATION*` 记开发校准计划、系数和是否启用清单。`DISCLOSURE*` 说明这些留出题此前用于哪些评分。[试跑](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PILOT.md) · [校准](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/CALIBRATION.md) · [披露](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/DISCLOSURE.md) |
| 修订、暂停和费用 | `AMENDMENT*` 与 `revision_N/` 保存计划冻结后的变更。`PAUSE_NOTE*`、`STOP*`、`BUDGET_STOP*` 保存暂停或门槛触发时的状态，是否已恢复须核对后续记录。`budget_ledger.json` 区分已知用量估价与未知预留。[修订六](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/revision_6/AMENDMENT.md) · [预算停止实例](../work/gpt4scene_smoke/results/analysis_v2/BUDGET_STOP.md) · [费用账本](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/budget_ledger.json) |
| 样本和请求 | `selection.json` 记录题号、任务与场景。`*request_plan.json`、`request_manifest.json` 记录输入或输入的路径与摘要。`requests/`、`responses/`、`attempts/` 和 `runtime/` 保存各实验的请求、回答与尝试记录。具体可取回哪些图像或原始请求体，以该实验的公开清单为准。[请求清单](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/request_manifest.json) · [基线运行记录](../work/gpt4scene_smoke/results/baseline_v1/attempts/) |
| 校验、封存、得分 | `*.sha256`、`*.sha256.json` 或 `freeze.json` 保存文件摘要。`predictions_*.json` 封存待评分的预测，`scores_*.json` 保存评分；逐题得分还常见于 `paired_scores.json`、`per_question.json`。[预测摘要](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/predictions_B.sha256) · [B 的评分](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/scores_B.json) · [逐题配对分](../work/gpt4scene_smoke/results/vsi_v2/paired_scores.json) |
| 结论 | `README*`、`REPORT*`、`FINDINGS*` 汇报效果。`POSTHOC*` 是结果发布后的补充描述。历史中断快照、最终报告的区分见[实验总索引](../work/gpt4scene_smoke/results/README.md)。[GPT-4o 正式 A 报告](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/REPORT_A.md) · [事后格式分析](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/POSTHOC_FORMAT.md) |

## 本地复现输入

2026-11-26 盘点的主工作副本中有 5,450 个未跟踪文件，可以逐项对应已跟踪的实验输入，共 611,668,769 字节。下表以仓库根目录为起点。这些文件是图片与标注的本地复现输入；原始数据和预处理副本合计约 612 MB。ScanNet 衍生图像及其数据分发受原许可约束，复现时须通过获准的数据源取得。仓库保留脚本、选帧清单及校验记录。

| 实验 | 输入 | 文件数 | 逻辑字节 |
|---|---|---:|---:|
| `baseline_v1` | 原图与 BEV | 1,551 | 285,689,116 |
| `baseline_v1` | 预处理图像 | 1,598 | 99,288,759 |
| `improve_v1` | 原图与 BEV | 759 | 140,302,830 |
| `improve_v1` | 训练标注 | 1 | 5,388,753 |
| `improve_v1` | 预处理图像 | 1,541 | 80,999,311 |

### 获取与重建

1. 两个实验的原图与 BEV 来自 Hugging Face 数据集 `alexzyqi/GPT4Scene-All` 的 `images_2D.zip`、`images_3D.zip`。仓库下 `work/gpt4scene_smoke/data/annotation/selected_images_mark_3D_val_32.json` 给出场景选帧顺序，两个实验的 [baseline_v1 输入清单](../work/gpt4scene_smoke/results/baseline_v1/input_manifest.json) 和 [improve_v1 输入清单](../work/gpt4scene_smoke/results/improve_v1/input_manifest.json) 记录使用过的原始路径。2,310 份现有原图均已按 `results/protocol_revision_v2/metadata_sources/images_2D_zip_members.json` 或 `images_3D_zip_members.json` 核对未压缩长度和 CRC32。现存本地下载审计记录另有 2,123 份，归在 b 类。

2. 从仓库的 `work/gpt4scene_smoke/` 运行素材准备入口。在独立复现副本中，`python3 baseline_v1.py assets` 构造第一轮输入，`python3 improve_v1_prepare.py assets` 构造开发集输入并生成 R384。两者都会写各实验目录中的素材和清单，缺图时会尝试联网取图。原代码按冻结顺序将全分辨率帧拼成 A 图或缩到 512 长边，R384 支路缩到 384，具体取整和 JPEG 编码沿用原脚本。历史清单的绝对路径随机器变化，跨机器核对时以实验目录以下的相对路径和图像哈希为准。

3. `results/baseline_v1/frozen_hashes.json` 和 `results/improve_v1/frozen_hashes.json` 的历史 SHA256 与各自的 `frozen_hashes.sha256` 均匹配。两份清单直接核实 2,380 张 A/P 输入图的 SHA256。另有 759 张 R384 图，其路径载于 `improve_v1/dev_request_plan.json` 与 `improve_v1/ablation_inputs/`；R384 晚于共用图像冻结步骤生成，原两份 `frozen_hashes.json` 没有这些图的 SHA256。本轮逐图计算的 SHA256 随本地审计表保存。

4. `results/improve_v1/fewshot_source.md` 和 `fewshot_manifest.json` 指向 ScanQA 官方数据准备说明与训练标注下载地址；将 `ScanQA_v1.0_train.json` 放在 `results/improve_v1/metadata/`。现有文件 5,388,753 字节，SHA256 为 `fbf4f3753323cf66484911ad5b9b52c8b30bbd150b3d6dedb1126b677f609898`，与历史 `training_sha256` 相同。

本地单独交付的 5,450 项 SHA256 表的 SHA256 为 `5538476c479d435213ecb3e8cfe926e7a52f26ce89098a19a45fcadd87f9cf8e`。该摘要为本次盘点生成；历史依据见[基线冻结记录](../work/gpt4scene_smoke/results/baseline_v1/frozen_hashes.json)、[开发集冻结记录](../work/gpt4scene_smoke/results/improve_v1/frozen_hashes.json)及[训练标注来源](../work/gpt4scene_smoke/results/improve_v1/fewshot_source.md)。
