# 实验代号与读表约定

各个实验从[实验总索引](../work/gpt4scene_smoke/results/README.md)进入。读任何一个差值之前，先弄清三件事：用的是哪个题集，比的是哪两个条件，分母是多少。模型、输入条件和路由组件是三套不同的代号，常常组合在一起出现，例如 `q36_RL` 指 q36 在“原视频帧加物体清单”条件下的回答。

## 模型和生成设置

| 简称 | 请求里的模型名 | 设置与例外 |
| --- | --- | --- |
| q3 | `qwen3-vl-plus` | 北京地域的 API 别名。千问的常规看图条件都用 `temperature=0`、`top_p=1`、`enable_thinking=false`、`max_tokens=256`。[配置 P](../work/gpt4scene_smoke/results/baseline_v1/config_P.md) |
| q36 | `qwen3.6-plus-2026-04-02` | 带日期的固定版本。在物体清单对照里与 q3 用同样的采样和输出设置。[双模型预注册](../work/gpt4scene_smoke/results/vsi_objlist_v1/PREREGISTRATION.md) |
| Kimi | `kimi-k2.5` | 这一轮关闭思考，采样参数同样为 0 和 1，输出上限 256。修订后，数值题的提示多了一句“只输出数字”。[预注册](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PREREGISTRATION.md) · [修订](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/AMENDMENT.md) |
| GPT-4o | `gpt-4o-2024-08-06` | 固定快照。请求带 `temperature=0`、`top_p=1`、`max_tokens=256`、`seed=0`，图像用 `detail="high"`，不传 `enable_thinking`。VSI 数值题的提示和解析规则以修订后的记录为准。[请求构造](../work/gpt4scene_smoke/gpt4o_vsi_v1_inputs.py) · [A 报告](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/REPORT_A.md) |

思考模式本身是实验因素时，要看那个条件自己的设置。例如 q36 思考试跑里的 TH 和 THL 开启思考，`max_tokens=4096`，只从最终回答里解析答案；同一轮里关闭思考的 U32、U64，上限仍是 256。[思考试跑计划](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/PLAN.md)

## 题集与分母

| 名称 | 题数与扫描数 | 用途与来源 |
| --- | --- | --- |
| ScanQA val 测试 / 开发 | 测试 500 题、47 个场景；开发 200 题、23 个场景。 | 测试集是 baseline_v1 固定下来的验证集子集；improve_v1 的开发场景与测试场景不重叠。[测试抽样](../work/gpt4scene_smoke/results/baseline_v1/sampling_summary.md) · [开发集](../work/gpt4scene_smoke/results/improve_v1/README.md) |
| VSI-A | 正式 483 题、46 个 ScanNet 扫描。 | vsi_v1 的 debiased 配置里，输入齐全的有 493 题，其中 10 题留作试跑。[覆盖清单](../work/gpt4scene_smoke/results/vsi_v1/FEASIBILITY.md) · [正式与试跑题号](../work/gpt4scene_smoke/results/vsi_v1/selection.json) |
| VSI-B，后来常记作 dev | 正式 570 题、45 个扫描。 | vsi_v2 在同一批场景的 full 配置里去掉 VSI-A 的全部 493 题，剩下 580 道新题，其中 10 道用于试跑。这 570 道后来成了路由器的开发集。[选题报告](../work/gpt4scene_smoke/results/vsi_v2/SELECTION.md) · [开发集声明](../work/gpt4scene_smoke/results/metric_tool_check_v2/DEV_SET_DECLARATION.md) |
| 第一批留出 h1 | 184 题、42 个扫描：绝对距离 85、房间面积 30、物体尺寸 69。 | VSI-A 里的三类度量题，看图基线用 R_G32。另外报告的 483 题成绩，是 VSI-A 全部题型的基线。[两批逐题名单](../work/gpt4scene_smoke/results/routed_confirm_v1/selection.json) · [GPT-4o 预注册](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/PREREGISTRATION.md) |
| 第二批留出 h2 | 202 题、40 个新扫描：绝对距离 96、房间面积 30、物体尺寸 76。 | 看图基线用 R_U32。更早的度量工具确证只用了其中的距离题和面积题，共 126 题、38 个扫描。场景按完整的扫描 ID 区分。[路由器题集](../work/gpt4scene_smoke/results/routed_confirm_q3_v1/PREREGISTRATION.md) · [新场景选题](../work/gpt4scene_smoke/results/vsi_metric_confirm_v2/SELECTION.md) |

## 图像与提示条件

| 实验与代号 | 输入 |
| --- | --- |
| ScanQA baseline_v1 的 A、P | A 把 8 张带编号帧拼成一张图，每格 256 像素、4 列，不给 BEV。P 先给一张 BEV 鸟瞰图，再按公开的选帧顺序给 32 帧，共 33 张单独的图，长边 512 像素。[A 配置](../work/gpt4scene_smoke/results/baseline_v1/config_A.json) · [P 配置](../work/gpt4scene_smoke/results/baseline_v1/config_P.md) |
| factors_v1、vsi_v1 的 M / U、B / N、4 / 8 / 32 | 第一位：M 保留跨帧一致的红色实例编号，U 是用修图去掉编号的帧。第二位：B 附 BEV，N 不附。末尾的数字只算帧，例如 M_B_32 是 32 帧加一张 BEV，M_N_32 是 32 张带编号帧。U 条件都不附 BEV。[因素设计表](../work/gpt4scene_smoke/results/factors_v1/PREREGISTRATION.md) · [VSI 条件表](../work/gpt4scene_smoke/results/vsi_v1/PREREGISTRATION.md) |
| vsi_v2 的 R_G32、R_U32 | 都用从没画过编号的原视频帧。G32 取与 GPT4Scene 选帧时刻对齐的 32 帧，U32 在整段视频上均匀取 32 帧。它们和经过修图的 U_N_32 是不同的条件，分开比较。[对齐报告](../work/gpt4scene_smoke/results/vsi_v2/FRAME_MATCH.md) · [输入实现](../work/gpt4scene_smoke/vsi_v2_inputs.py) |
| vsi_v1 / v2 的 T_0 | 只给题目和同样的作答要求，选择题另给选项；不给图像、BEV 和物体清单。[v1 输入](../work/gpt4scene_smoke/vsi_v1_inputs.py) · [v2 输入](../work/gpt4scene_smoke/vsi_v2_inputs.py) |
| vsi_objlist_v1 的 +L、RL、ML、TL | L 指在题目前附上 Mask3D 预测的实例 ID、类别、三维中心和尺寸。R+L（RL）配 R_G32 原帧，M+L（ML）配 M_N_32 编号帧，T+L（TL）只给清单和题目、不给图。清单的标题会根据图上有没有画 ID 而调整。后来的路由器在 h2 上也把清单放在 R_U32 帧之前。[清单预注册](../work/gpt4scene_smoke/results/vsi_objlist_v1/PREREGISTRATION.md) · [路由器两批输入](../work/gpt4scene_smoke/results/routed_confirm_q3_v1/PREREGISTRATION.md) |
| vsi_reason_pilot_v1 的 U32、U64、TH、TH+L | 这里的 U 指均匀抽取的原视频帧，不是去编号。TH 是 R_G32 加思考模式，TH+L（代码里写作 THL）是同样的帧加清单再开思考。修订后，U 条件各评 265 题，思考条件各评一个 100 题的分层子集。[条件与输入](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/PLAN.md) · [修订记录](../work/gpt4scene_smoke/results/vsi_reason_pilot_v1/AMENDMENT.md) |

## 工具与路由组件

| 代号与定义它的实验 | 答案怎么来 |
| --- | --- |
| V_unique，metric_tool_check_v2 | 依次用精确匹配、同义词和中心词，把题目里的类别对应到预测标签。同类候选框体积相交，或中心相距小于 0.5 米，就连在一起，每个连通分量合并成一个实例。只有每个所需类别都恰好剩下一个分量，才算覆盖；距离题两端共用同一个原始实例时，退回模型答案。混合答案里能用工具值的用工具值，其余用模型的原答案。[定义和冻结的同义词表](../work/gpt4scene_smoke/results/metric_tool_check_v2/PLAN.md) |
| B1、B2，offline_fusion_v1 | 只用于工具覆盖到的题。B1 取工具值和模型估计的几何平均；B2 先按模型和题型校正模型估计，再与工具值取几何平均。路由器 v1 的面积题用的是 B2，工具值是物体框水平投影的凸包面积，系数在开发集上拟合。[融合计划](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md) · [路由器预注册](../work/gpt4scene_smoke/results/routed_confirm_v1/PREREGISTRATION.md) |
| 距离 C1、C2、C3，offline_fusion_v1 | 只有唯一匹配时直接用工具值。两个类别有多种匹配时，枚举各分量之间的最近框距作为候选。C1 选对数尺度上离模型估计最近的候选；C2 只在候选与模型估计之比落在 [0.5, 2] 内时采用；C3 在同样的门槛内取二者的几何平均。零值、平局和回退的细节见[方法 C](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md)。 |
| 相对距离 A_min、尺寸 C3，router_ext_screen_v1 → router_v2_confirm_v1 | A_min 对每个选项，求它所有匹配框到目标框的最小距离，选出唯一最近的选项；覆盖不到时退回看图答案。尺寸 C3 以各分量框的最长边作候选，按对数距离选最近的候选，只有候选与模型估计之比在 [0.5, 2] 内时才取几何平均。注意：这里的 C3 是**尺寸**候选，上一行的 C3 是**距离**候选。[开发筛选定义](../work/gpt4scene_smoke/results/router_ext_screen_v1/PLAN.md) · [扩展确证](../work/gpt4scene_smoke/results/router_v2_confirm_v1/PREREGISTRATION.md) |

## 指标与统计

- **ScanQA** 有好几种口径。baseline_v1 同时报告严格 EM、上游官方的 EM@1 和 refined EM，还有 ROUGE-L、CIDEr 等语言指标；factors_v1 以严格 EM 为主；analysis_v2 另外让预测和参考答案经过同样的清洗，再算一版 EM@1。引用数字时，请连同指标名一起写。[最终基线](../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md) · [因素实验主指标](../work/gpt4scene_smoke/results/factors_v1/PREREGISTRATION.md) · [清洗定义](../work/gpt4scene_smoke/results/analysis_v2/preregistration.md)
- **VSI-Bench** 选择题看选项字母的准确率，数值题用 MRA：对 0.50、0.55、…、0.95 每个阈值，检查相对误差是否不超过 1 减阈值，再取这十次判断的平均。逐题平均时每道题权重相同；官方汇总先求各任务的平均分（方向题的几个子类合并成一个任务），再对任务等权平均。结果表通常把 0–1 的分数乘以 100 显示。[官方评分实现与上游版本](../work/gpt4scene_smoke/vsi_v1_scoring.py) · [逐题主指标](../work/gpt4scene_smoke/results/vsi_v2/PREREGISTRATION.md)
- **路由器确证** 在同一道题上计算“路由器减看图基线”。逐题配对 bootstrap 1,000 次（seed 0），取百分位 95% 区间；双侧符号翻转置换检验 10,000 次（seed 0）；场景聚类区间按完整扫描重采样，抽中的扫描保留其全部题目。每批在本批的确证假设之间做 Holm 校正。两批之间用逆方差加权做固定效应合并，但是否确证仍按每批各自的结果判断。其他实验各有方案，读之前先看对应的文件，例如 ScanQA 基线的配对比较用的是 McNemar 检验。[路由器的检验与合并](../work/gpt4scene_smoke/results/routed_confirm_v1/PREREGISTRATION.md) · [基线的配对检验](../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md)

## 归档文件怎么查

| 要查什么 | 看哪些文件 |
| --- | --- |
| 方案和规则是什么时候定的 | `PREREGISTRATION*` 是正式实验开始前写下的方案。有的模型先做了兼容性探测和开发集校准，之后才冻结留出集的预注册。`PLAN*` 既用于离线开发，也用于付费探索；`DEV_SET_DECLARATION*` 写明开发集是什么、与留出集怎样隔开。[Kimi 预注册](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PREREGISTRATION.md) · [离线计划](../work/gpt4scene_smoke/results/offline_fusion_v1/PLAN.md) · [开发集声明](../work/gpt4scene_smoke/results/offline_fusion_v1/DEV_SET_DECLARATION.md) |
| 试跑、校准，以及留出题以前的用途 | `PILOT*` 记录解析检查和估价；`CALIBRATION*` 记录开发集校准的计划、系数，以及是否启用清单；`DISCLOSURE*` 说明这些留出题此前用于哪些评分。[试跑](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/PILOT.md) · [校准](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/CALIBRATION.md) · [披露](../work/gpt4scene_smoke/results/routed_confirm_kimi_v1/DISCLOSURE.md) |
| 修订、暂停和费用 | `AMENDMENT*` 和 `revision_N/` 记录计划冻结之后的改动；`PAUSE_NOTE*`、`STOP*`、`BUDGET_STOP*` 记录暂停或触发门槛时的状态，后来有没有恢复，要看之后的记录；`budget_ledger.json` 把已知用量的估价和未知预留分开记。[修订六](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/revision_6/AMENDMENT.md) · [预算停止示例](../work/gpt4scene_smoke/results/analysis_v2/BUDGET_STOP.md) · [费用账本](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/budget_ledger.json) |
| 样本和请求 | `selection.json` 记录题号、任务和场景；`*request_plan.json`、`request_manifest.json` 记录输入本身，或输入的路径和摘要；`requests/`、`responses/`、`attempts/` 和 `runtime/` 保存请求、回答和每次尝试的记录。能取回哪些图像或原始请求体，以该实验公开的清单为准。[请求清单](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/request_manifest.json) · [基线运行记录](../work/gpt4scene_smoke/results/baseline_v1/attempts/) |
| 校验、封存和得分 | `*.sha256`、`*.sha256.json` 或 `freeze.json` 保存文件摘要；`predictions_*.json` 是封存后待评分的预测，`scores_*.json` 是评分结果；逐题得分还常放在 `paired_scores.json`、`per_question.json` 里。[预测摘要](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/predictions_B.sha256) · [B 部分评分](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/scores_B.json) · [逐题配对得分](../work/gpt4scene_smoke/results/vsi_v2/paired_scores.json) |
| 结论 | `README*`、`REPORT*`、`FINDINGS*` 报告结果，`POSTHOC*` 是结果公布后补充的描述性分析。哪个是中断时的旧快照、哪个是最终报告，见[实验总索引](../work/gpt4scene_smoke/results/README.md)。[GPT-4o 正式 A 报告](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/REPORT_A.md) · [事后格式分析](../work/gpt4scene_smoke/results/gpt4o_vsi_v1/POSTHOC_FORMAT.md) |

## 本地复现输入

2026-11-26 盘点时，主工作副本里有 5,450 个未跟踪文件，每一个都能对应到已跟踪的实验输入，共 611,668,769 字节（约 612 MB），包括原始数据和预处理后的副本。它们是复现所需的图像和标注，但没有放进仓库：ScanNet 衍生图像的分发受原许可约束，复现时要从获准的数据源取得。仓库里保留了脚本、选帧清单和校验记录。

| 实验 | 输入 | 文件数 | 逻辑字节 |
|---|---|---:|---:|
| `baseline_v1` | 原图与 BEV | 1,551 | 285,689,116 |
| `baseline_v1` | 预处理图像 | 1,598 | 99,288,759 |
| `improve_v1` | 原图与 BEV | 759 | 140,302,830 |
| `improve_v1` | 训练标注 | 1 | 5,388,753 |
| `improve_v1` | 预处理图像 | 1,541 | 80,999,311 |

### 获取与重建

1. 两个实验的原图和 BEV 来自 Hugging Face 数据集 `alexzyqi/GPT4Scene-All` 中的 `images_2D.zip` 和 `images_3D.zip`。仓库里的 `work/gpt4scene_smoke/data/annotation/selected_images_mark_3D_val_32.json` 给出每个场景的选帧顺序，[baseline_v1 输入清单](../work/gpt4scene_smoke/results/baseline_v1/input_manifest.json)和 [improve_v1 输入清单](../work/gpt4scene_smoke/results/improve_v1/input_manifest.json)记录了用过的原始路径。现有的 2,310 份原图都已按 `results/protocol_revision_v2/metadata_sources/images_2D_zip_members.json` 或 `images_3D_zip_members.json` 核对过未压缩长度和 CRC32。另外 2,123 份下载审计记录已经补传进仓库。

2. 在仓库的 `work/gpt4scene_smoke/` 下运行素材准备入口：在单独的复现副本中，`python3 baseline_v1.py assets` 生成第一轮输入，`python3 improve_v1_prepare.py assets` 生成开发集输入和 R384 图。两者都会把素材和清单写进各自的实验目录，缺图时会尝试联网下载。原代码按冻结的顺序，把全分辨率帧拼成 A 图或缩到长边 512，R384 分支缩到 384；取整和 JPEG 编码方式都沿用原脚本。历史清单里的绝对路径因机器而异，跨机器核对时，以实验目录下的相对路径和图像哈希为准。

3. `results/baseline_v1/frozen_hashes.json` 和 `results/improve_v1/frozen_hashes.json` 里的历史 SHA256，与各自的 `frozen_hashes.sha256` 都对得上；这两份清单可以直接核对 2,380 张 A/P 输入图的 SHA256。另有 759 张 R384 图，路径记在 `improve_v1/dev_request_plan.json` 和 `improve_v1/ablation_inputs/` 里。R384 图是在共用图像冻结之后才生成的，所以原来两份 `frozen_hashes.json` 里没有它们的 SHA256；这次逐张算出的 SHA256 保存在本地审计表里。

4. `results/improve_v1/fewshot_source.md` 和 `fewshot_manifest.json` 指向 ScanQA 官方的数据准备说明和训练标注的下载地址；下载后把 `ScanQA_v1.0_train.json` 放到 `results/improve_v1/metadata/`。现有文件 5,388,753 字节，SHA256 为 `fbf4f3753323cf66484911ad5b9b52c8b30bbd150b3d6dedb1126b677f609898`，与历史记录里的 `training_sha256` 一致。

这 5,450 个文件的逐项 SHA256 表单独保存在本地，表文件本身的 SHA256 是 `5538476c479d435213ecb3e8cfe926e7a52f26ce89098a19a45fcadd87f9cf8e`，由这次盘点生成。历史依据见[基线冻结记录](../work/gpt4scene_smoke/results/baseline_v1/frozen_hashes.json)、[开发集冻结记录](../work/gpt4scene_smoke/results/improve_v1/frozen_hashes.json)和[训练标注来源](../work/gpt4scene_smoke/results/improve_v1/fewshot_source.md)。
