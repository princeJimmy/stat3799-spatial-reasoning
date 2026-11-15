# STAT3799 毕业设计：Spatial AI 与多视角空间问答

## 当前状态（2026-11-16）

项目研究的问题是：不微调、只调用 API 视觉语言模型时，GPT4Scene 这类 3D 先验（跨帧编号、BEV、Mask3D 物体框）对 3D 空间问答到底有没有用，在什么条件下有用。

**方法已定稿为“按题型使用 3D 信息的路由器 v1”。** 它在两批留出数据、两个模型上都通过了预注册的主假设，度量类题目（绝对距离、房间面积、物体尺寸）的 MRA 提高约 9 到 13 分。

路由器 v1 的规则（题型从题目模板判断，不看答案；全部规则和系数只在 570 道开发题上制定后冻结）：

| 题型 | 做法 | 额外成本 |
| --- | --- | --- |
| 绝对距离 | Mask3D 给出多个候选距离时，选最接近模型看图估计的那个 | 无（离线） |
| 房间面积 | 模型答案乘校正系数，再与物体框凸包面积取几何平均 | 无（离线） |
| 物体尺寸 | 看图时附上 3D 物体清单（只对较强的模型启用） | 输入 token 约 +50% |
| 其余题型 | 看图答案不变 | 无 |

确证结果（路由器 − 看图基线，MRA 分；p 为每批四项假设内 Holm 校正后的值）：

| 假设 | qwen3.6-plus 第一批 | qwen3.6-plus 第二批 | qwen3-vl-plus 第一批 | qwen3-vl-plus 第二批 |
| --- | --- | --- | --- | --- |
| 合计（184 / 202 题） | +12.9，p = 0.0004 | +11.5，p = 0.0008 | +11.1，p = 0.0004 | +8.9，p = 0.0004 |
| 绝对距离 | +12.8，p = 0.009 | +5.3，p = 0.18 | +15.4，p = 0.002 | +11.6，p = 0.001 |
| 房间面积 | +21.3，p = 0.0004 | +25.3，p = 0.0008 | +19.3，p = 0.001 | +22.0，p = 0.002 |
| 物体尺寸（附清单） | +9.4，p = 0.010 | +13.8，p = 0.004 | +2.2，p = 0.54 | +0.3，p = 0.97 |

第一批是 vsi_v1 的 46 个 ScanNet 场景，第二批是 40 个此前未用过的场景。详见 [routed_confirm_v1](work/gpt4scene_smoke/results/routed_confirm_v1/README.md) 和 [routed_confirm_q3_v1](work/gpt4scene_smoke/results/routed_confirm_q3_v1/README.md)。

其余主要结论：

1. ScanQA 上，编号、BEV、物体清单、稀疏编号、同模型复核都没有显著作用，只有帧数有影响；模型的 EM 已接近两位标注者之间的一致率，这个数据集测不出空间推理的差别。上游评分代码对数字答案的 EM@1 恒为 0。
2. VSI-Bench 上，跨帧编号对 qwen3-vl-plus 有用（32 帧时 +5.5，两批题重复，并排除了去编号修图的影响），对更强的 qwen3.6-plus 无效（−2.1，不显著）。
3. 把完整的物体清单原样加入输入，整体有害（−3.7 / −3.0）：计数题被 Mask3D 的过分割拖累，尺寸题受益。
4. 帧数是影响最大的输入因素（VSI 上 4 帧比 32 帧低 11.3 分）。思考模式、均匀抽帧、64 帧在开发集上都没有带来提升。
5. 路由器之后尝试再加的两个组件（相对距离工具、尺寸题选实例）在开发集上过了筛选，但在留出数据上未获确证，没有采用。

需要注意的限制：只在 ScanNet 场景和两个千问模型上确证；依赖 Mask3D 预测框；距离和面积的答案部分由程序算出，属于工具增强的流程；部分留出题的参考答案此前评估过别的方法，各结果目录的 DISCLOSURE.md 有逐项说明。不同阶段的题目、输入和评分不同，分数不能跨阶段直接比较。

## 实验索引

全部实验都在 `work/gpt4scene_smoke/results/` 下，每个目录保存预注册或计划、冻结哈希、请求与原始返回、逐题评分和报告。确证性实验在发请求前预注册；失败和中断的记录保留；修改另写 AMENDMENT。

### 阶段一：同模型复核（10 月，计数题为主，样本 10–40 题）

| 实验 | 问题 | 结论 |
| --- | --- | --- |
| `paired10`、`count_diagnostic12` | 计数题的初步诊断 | 探索性 |
| `keyframe20` | 选关键帧、看清晰原图后复核 | 无效（[FINDINGS](work/gpt4scene_smoke/results/keyframe20/FINDINGS.txt)） |
| `evidence_integration20` | 全局证据整合复核 | 无效，纠正 4 题也改错 4 题（[FINDINGS](work/gpt4scene_smoke/results/evidence_integration20/FINDINGS.txt)） |
| `object_verify15`、`protocol_revision_v2` | 逐个核验编号绑定的物体 | 未达标 |
| `modification_acceptance` | 离线设计“何时接受修改”的规则 | 事后 9/20 对 7/20，待验证 |
| `fresh_validation40` | 在新场景预注册验证上述规则 | 不支持，18/40 对 19/40（[FINDINGS](work/gpt4scene_smoke/results/fresh_validation40/FINDINGS.txt)） |
| `spatial40` | 复核在非计数空间题上是否有效 | 无效（[FINDINGS](work/gpt4scene_smoke/results/spatial40/FINDINGS.txt)） |

### 阶段二：ScanQA 基线与评分上限（11 月 2 日，测试集 500 题 / 47 场景）

| 实验 | 问题 | 结论 |
| --- | --- | --- |
| [`baseline_v1`](work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md) | A（8 帧拼图）对 P（BEV + 32 帧分开输入） | P 25.8% 对 A 22.2%，p = 0.036 |
| [`improve_v1`](work/gpt4scene_smoke/results/improve_v1/README.md) | few-shot 提示词加后处理 | 27.0% 对 25.8%，不显著 |
| [`analysis_v2`](work/gpt4scene_smoke/results/analysis_v2/README.md) | 评分上限、去 BEV、16 帧、思考模式 | EM 已接近标注者一致率；去 BEV 和 16 帧不变差 |

### 阶段三：ScanQA 上的改进与组件分析（11 月 3–5 日）

| 实验 | 问题 | 结论 |
| --- | --- | --- |
| [`objlist_v1`](work/gpt4scene_smoke/results/objlist_v1/README.md) | 加 3D 物体清单 | +0.2，不显著 |
| [`factors_v1`](work/gpt4scene_smoke/results/factors_v1/README.md) | 编号 × BEV × 帧数 | 编号 0.0，BEV +0.1，4 帧 −3.7（p = 0.004） |
| [`gpt4o_v1`](work/gpt4scene_smoke/results/gpt4o_v1/README.md) | 在 GPT-4o 上复测编号 | +0.8 / +1.0，不显著 |
| [`sparse_v1`](work/gpt4scene_smoke/results/sparse_v1/README.md) | 稀疏编号、按题目选编号（两个模型） | 8 项比较 Holm p 均为 1 |

### 阶段四：VSI-Bench 组件分析（11 月 5–8 日，ScanNet 子集）

| 实验 | 问题 | 结论 |
| --- | --- | --- |
| [`vsi_v1`](work/gpt4scene_smoke/results/vsi_v1/README.md) | 编号 × BEV × 帧数，483 道去偏题 | 编号 +3.4（32 帧 +6.5）；BEV 无帮助；4 帧 −11.3 |
| [`vsi_v2`](work/gpt4scene_smoke/results/vsi_v2/README.md) | 570 道新题确认，加原视频帧对照 | 有编号 − 原视频帧 +5.5，p = 0.001 |
| [`vsi_v3`](work/gpt4scene_smoke/results/vsi_v3/README.md) | 换 qwen3.6-plus | 编号 −2.1，不显著 |
| [`vsi_objlist_v1`](work/gpt4scene_smoke/results/vsi_objlist_v1/README.md) | 加 3D 物体清单（两个模型） | −3.7 / −3.0，p = 0.044 |

### 阶段五：度量工具与路由器（11 月 10–16 日）

| 实验 | 问题 | 结论 |
| --- | --- | --- |
| [`metric_tool_check_v1`](work/gpt4scene_smoke/results/metric_tool_check_v1/README.md) | Mask3D 框算出的度量够不够准（离线） | 唯一匹配时很准，覆盖率不足，不通过 |
| [`metric_tool_check_v2`](work/gpt4scene_smoke/results/metric_tool_check_v2/README.md) | 改进类别对齐、合并重复实例（离线） | 距离 +8.8，通过开发集判定 |
| [`vsi_metric_confirm_v1`](work/gpt4scene_smoke/results/vsi_metric_confirm_v1/README.md) | 在 483 题场景上确证距离、面积工具 | 六项均为正，Holm 后未确证 |
| [`vsi_metric_confirm_v2`](work/gpt4scene_smoke/results/vsi_metric_confirm_v2/README.md) | 在 40 个新场景上再确证 | 距离 +0.1，失败；面积 +20.0（p = 0.065） |
| [`offline_fusion_v1`](work/gpt4scene_smoke/results/offline_fusion_v1/README.md) | 偏差校正、融合、模型辅助选实例（离线） | 距离选实例 +18.7、面积校正加融合 +29.3（开发集） |
| [`vsi_reason_pilot_v1`](work/gpt4scene_smoke/results/vsi_reason_pilot_v1/README.md) | 思考模式、思考加清单、均匀抽帧、64 帧 | 只有“清单 × 推理”交互过门槛，其余无提升 |
| [`routed_confirm_v1`](work/gpt4scene_smoke/results/routed_confirm_v1/README.md) | 路由器 v1 在两批留出题上确证（qwen3.6-plus） | **通过**，+12.9 / +11.5 |
| [`routed_confirm_q3_v1`](work/gpt4scene_smoke/results/routed_confirm_q3_v1/README.md) | 换 qwen3-vl-plus 重复 | **通过**，+11.1 / +8.9 |
| [`router_ext_screen_v1`](work/gpt4scene_smoke/results/router_ext_screen_v1/README.md) | 离线筛选扩展组件 | 30 项比较中 4 项过开发门槛 |
| [`router_v2_confirm_v1`](work/gpt4scene_smoke/results/router_v2_confirm_v1/README.md) | 确证相对距离工具和尺寸题选实例 | 未确证，不采用 |

## 目录导航

| 路径 | 内容与入口 |
| --- | --- |
| `outputs/` | 可交付的首次会议、研究提案与 2026-10-17 / 2026-10-22 进度汇报 PPTX；双语讲稿 ZIP 与 Overleaf `main.tex` |
| `output/pdf/` | 历史 PDF 输出位置；源目录当前为空，不能据此认为备份含全部论文 PDF |
| `output/github_backup_2026-10-31/` | 首次备份的清单、远端文件树、上传核验记录与仓库截图 |
| `output/github_sync_2026-11-02/` | 本次补传文件的大小、SHA256 与对应实验 |
| `work/stat3799_first_meeting/` | 首次会议及提案的构建/修改脚本、素材、候选 PPTX、预览与验证记录 |
| `work/stat3799_speech/` | 讲稿检查脚本与历史预览 |
| `work/progress_slides_20261017/` | 10 月 17 日进度汇报构建、导出、预览与验证材料 |
| `work/progress_slides_20261022/` | 10 月 22 日进度汇报构建、修改清单、内容、预览与验证材料 |
| `work/gpt4scene_smoke/` | 本项目的样例处理、API 适配、实验控制、离线分析与单元测试 |
| `work/gpt4scene_smoke/data/annotation/` | 已保存的 ScanQA/SQA3D 验证标注与选图清单 |
| `work/gpt4scene_smoke/data/images_2D/`、`data/images_3D/` | 已取得的样例图像；不代表完整 ScanNet 或全部论文数据 |
| `work/gpt4scene_smoke/results/` | 各轮冻结计划、输入清单、原始输出、逐题评分、费用估算和审计；按阶段的入口见上面的“实验索引” |
| `work/literature_code/` | 第三方源码快照，共 9 个直接子目录；其中 SpaceTools 主仓和 3 个组件属于同一论文，不能按目录数计论文数 |
| `.chart-data-*/` | 历史图表辅助数据；是否收录以导出清单为准 |
| `REFERENCES.md` | 起始 9 篇文献与本地源码的对应关系、原仓、快照版本和许可证位置 |

主要实验代码入口：

| 文件 | 用途 |
| --- | --- |
| `run.py`、`fetch_sample.py` | 样例输入准备、下载与单请求推理；`prepare` 不调用模型 |
| `paired_experiment.py` | 拼图 A 与拼图加 BEV 的 B 配对实验 |
| `count_diagnostic.py`、`count_scoring_v2.py` | 计数诊断与固定数量评分 |
| `object_verify.py`、`analyze_object_verify.py` | 固定对象/帧核查及离线分析 |
| `object_protocol_v2.py`、`build_human_review_packet.py` | 数字可见性、物理候选、编号绑定和空间条件分开的协议与人工复核材料 |
| `keyframe_experiment.py`、`keyframe_analysis.py`、`keyframe_reference_audit.py` | 关键帧选择、复核、评分和参考审计 |
| `evidence_integration_experiment.py`、`evidence_integration_analysis.py` | 全局证据整合 D 与基线 A/C 的比较 |
| `modification_acceptance.py`、`modification_acceptance_details.py` | 使用已有输出的零新增调用接受规则回放与修改明细导出 |
| `fresh_validation_*.py`、`ledger_protocol.py` | 新场景计数验证、冻结输入、实例清单与原始结果评分 |
| `spatial_*.py` | 非计数空间关系实验的图像准备、冻结、推理与宽松/严格评分 |
| `reference_ceiling.py`、`baseline_v1*.py`、`improve_v1_*.py`、`analysis_v2_*.py` | ScanQA 基线、提示词改进、评分上限与消融 |
| `objlist_v1*.py`、`marker_removal.py`、`factors_v1*.py`、`gpt4o_v1_*.py`、`sparse_v1_*.py` | 3D 物体清单、去编号修图、编号 × BEV × 帧数、GPT-4o 复测、稀疏编号 |
| `vsi_v1_*.py`、`vsi_v2_*.py`、`vsi_v3_*.py`、`vsi_objlist_v1_*.py` | VSI-Bench 的输入准备、官方评分（`vsi_v1_scoring.py`）、组件分析与换模型重复 |
| `metric_tool_check_v1.py`、`metric_tool_check_v2.py`、`offline_fusion_v1.py`、`router_ext_screen_v1.py` | 离线的度量工具、融合与选实例、扩展组件筛选（零 API 调用） |
| `vsi_metric_confirm_v*_*.py`、`vsi_reason_pilot_v1_*.py`、`routed_confirm_*.py`、`router_v2_confirm_v1_*.py` | 度量工具确证、推理与帧数试跑、路由器 v1 确证与重复、路由器 v2 确证 |
| `test_*.py` | 本项目测试；合成测试结果不能当作视觉准确率 |

上述文件均在 `work/gpt4scene_smoke/`。第三方仓库内的训练/推理环境另按其原始文档处理，不能把本项目轻量回放环境视为它们的完整运行环境。

## 早期背景（10 月）

本节写于项目早期，其中“当前重点问题”指的是当时的复核实验；项目现在的问题和结论见最上面的“当前状态”。

项目围绕 Spatial AI：如何把多视角图像或视频中的物体语义、跨视角身份与空间证据，组织成可供语言模型查询和核查的表示。早期材料讨论物体记忆、主动观察、几何对齐、空间 SFT/RL 和语义 3D 表示；当前实际实验从作者公开的 GPT4Scene 预处理图像与标注出发，在个人电脑上完成输入处理与日志管理，通过远程视觉语言模型 API 推理。

当前重点问题是：补充 BEV、关键帧原图、对象声明或全局证据复核，能否纠正空间计数错误，同时避免把原本正确的初答改错。对象编号可读、字段齐全、引用多个帧及同模型多次调用一致，均不能单独证明物体身份或视觉判断正确。跨帧合并、排除与数量评分需要分别检查。

## 早期实验的详细记录（10 月至 11 月 2 日）

本节是 11 月 2 日之前写下的详细说明，原样保留；之后的实验见上面的“实验索引”和各目录的 README。

| 结果目录 | 已有内容及主要结论 |
| --- | --- |
| `scanqa_scene0011_00_q0/` | 单场景、单问题真实 API smoke test；并非论文完整 benchmark |
| `paired10/` | 3 场景 10 题探索性比较：A 4/10，B 3/10；加入 BEV 未在该小样本上提高严格匹配分数 |
| `count_diagnostic12/` | 计数条件、对象观察和事后诊断，保留计划、原始输出与偏离记录 |
| `object_verify15/` | 12 条固定 ID/帧观察加 3 次整帧扫描；15 次调用完成，但核验模块未达到完整验收目标 |
| `protocol_revision_v2/` | 离线协议修订、合成分支测试、作者预测属性核查与人工复核界面；现有交付记录仍显示等待真实使用者填写，不能报告完成人工标注后的效果 |
| `keyframe20/` | 20 题、10 场景、60 次调用：A 7/20，重复检查 B 7/20，高清关键帧复核 C 6/20；未观察到净准确率改善 |
| `evidence_integration20/` | 另 20 题、10 个新场景：A 7/20、C 4/20、D 7/20。D 纠正 4 题也改错 4 题，未超过 A；14 题无已解析参考数量冲突层为 A 6/14、D 5/14 |
| `modification_acceptance/` | 固定 7 案例与 8 条候选的事后开发回放，新增 API 调用为 0；该阶段未独立验证，后续验证见 `fresh_validation40/`；默认仍为 `keep_A` |
| `fresh_validation40/` | **已完成**：40 题、20 个新场景。A/D/E 为 19/40、13/40、11/40；`increase_new_visible` 为 18/40，未超过 A，两项预注册假设均不支持。102 次请求，18 次传输失败，另有 18 格因初答失败阻塞，未重试；原分母与失败均保留。见 [逐题报告](work/gpt4scene_smoke/results/fresh_validation40/paired_results.txt) |
| `spatial40/` | **已完成**：40 道非计数空间关系题、20 个新场景。A/R/S 宽松评分为 15/40、14/40、15/40，严格评分为 9/40、7/40、9/40；两项预注册假设均不支持。130 次请求尝试含 10 次自动重试，119 格 `ok`、Q31_R 网络失败；三组均返回的 39 题宽松评分均为 14/39。见 [逐题报告](work/gpt4scene_smoke/results/spatial40/paired_results.txt) |
| `baseline_v1/` | 500 题分层测试集（47 场景）+ 100 题重复：A 22.2%、P 25.8% 严格 EM（p=0.036）。**以 `resume_20261102_01/final/README.md` 为准**；目录顶层 README 是中断时的旧快照 |
| `improve_v1/` | 200 题开发集选出 few-shot＋后处理（S2_post），500 题测试 25.8%→27.0%，差值 95%CI −1.2 至 +3.6，不显著 |
| `analysis_v2/` | 参考一致性上限（模型单参考 EM 已与标注者间一致性持平；上游 EM@1 对数字答案恒判 0）；测试集去 BEV +1.2、16 帧 +0.6，均不显著；开发集思考模式 −2.0 |

最新解释见 [fresh40 结论](work/gpt4scene_smoke/results/fresh_validation40/FINDINGS.txt) 与 [spatial40 结论](work/gpt4scene_smoke/results/spatial40/FINDINGS.txt)；事后分析均单独标注。狭窄的“净数值增加且存在新增可见对象声明”候选在开发集为 9/20，在 fresh40 新场景为 18/40，低于保留初答的 19/40，开发收益未复现。spatial40 中 R 的宽松净减少 1 题来自网络失败，不能据此归因于成功返回的复核改错。默认仍保留初答 A。历史开发过程见 [修改接受回放](work/gpt4scene_smoke/results/modification_acceptance/FINDINGS.txt) 与 [全局证据整合](work/gpt4scene_smoke/results/evidence_integration20/FINDINGS.txt)。

不同轮次的题目、输入、提示与评分版本并不完全相同，不能把各轮分数直接拼成一个统一准确率。数量参考冲突及部分不可解析标记保留；匹配一个冲突参考并没有解决真实数量分歧。历史费用是当时目录价估算与保存用量，不是本次上传或回放的新费用，也不代表当前价格或实际账单。

## 离线查看、测试与回放

阅读现有 `FINDINGS.txt`、`paired_results.txt`、`comparison.json`、`ledger.json` 和审计记录不需要 API 凭据。历史记录中的绝对路径用于溯源，换电脑后可能失效；代码运行时应使用当前仓库路径并把新输出写到新目录。

接受规则回放与相应数量评分测试仅依赖 Python 标准库，不需要安装或运行第三方模型代码。从仓库根目录进入：

```bash
cd work/gpt4scene_smoke
python3 -m unittest -v test_count_scoring_v2 test_modification_acceptance
```

在新目录回放已保存的 A/C/D 输出，避免覆盖历史结果。`development_history.json` 是该回放必需的已保存历史输入，因此先复制它：

```bash
mkdir -p results/local_acceptance_replay
cp results/modification_acceptance/development_history.json results/local_acceptance_replay/
python3 modification_acceptance.py \
  --source results/evidence_integration20 \
  --out results/local_acceptance_replay
```

该流程读取已有 manifest、ledger 和评分记录，先保存选择决定，再联接标签；不发模型请求。新目录包含 `decisions.json`、`evaluation_labels.json`、`replay_results.json` 与 `paired_acceptance.txt` 等。候选规则与代码哈希被冻结，修改候选或源码后应使用新的开发版本/输出目录。历史记录保存的接受规则单元测试摘要是 27 项通过；这只是已有记录，本次备份不会把它重标为新运行结果。

人工复核入口为 `results/protocol_revision_v2/human_review/human_review.html`，原图已内嵌，可直接离线打开，具体填写与校验见同目录的 `instructions.txt`。标注者已知旧结果的状态应如实保留；字段校验不等于视觉真值。

如需图像准备和其他本项目测试，Python 环境还需 Pillow 与 requests。依赖安装需要网络时，可先在联网环境准备安装包；离线回放本身不要求安装全部第三方仓库依赖。以下只从已有样例生成新输入，不调用 API：

```bash
python3 run.py prepare --output results/local_smoke
```

构建幻灯片的脚本包含原电脑的 runtime 路径，重新构建前需按本机环境调整。已有 PPTX 与预览可以直接查看；仓库不会因保存这些脚本而自动具备原机器的完整构建环境。

## API 配置与凭据

真实 `.env`、`.env.local`、`.env.mainland`、API 密钥及其他凭据不随备份上传。需要真实推理时，在本机新建 `work/gpt4scene_smoke/.env.local`，只把实际值保存在本机，例如：

```dotenv
VLM_MODEL=YOUR_MODEL_ID
VLM_API_URL=https://YOUR_PROVIDER_HOST/YOUR_API_PATH
DASHSCOPE_API_KEY=YOUR_LOCAL_KEY
```

代码也支持 `OPENAI_API_KEY`、`GEMINI_API_KEY` 与统一覆盖项 `VLM_API_KEY`；应只配置所选服务需要的键，地址和模型按实际服务账户填写。这里全部是占位符。`run.py` 的环境变量优先于配置文件，可用 `--env-file` 显式选择本机文件。真实 `infer` 会发送请求；`--dry-run` 只准备请求信息。备份与上述离线回放不需要真实凭据。

## 历史备份说明

以下是 10 月 31 日和 11 月 2 日两次备份时写下的说明，原样保留。文中“当前默认仍保留初答 A”等表述只针对当时的复核实验，不代表项目现状。

**2026-11-02 结果更新：** 已追加 [baseline_v1 完整基线汇总](work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md) 与 [improve_v1 开发及测试汇总](work/gpt4scene_smoke/results/improve_v1/README.md)。`baseline_v1/` 根目录保留历史中断快照，完整 500 题基线以 `resume_20261102_01/final/` 为准。

本次追加包括冻结清单、请求记录、原始响应、逐题评分、token/耗时记录和统计报告。原始及缩放图片、第三方依赖和下载缓存未重复上传；来源、图像路径及哈希保留在各结果目录的清单中。

本仓库保存毕业设计当前工作目录的完整项目备份：研究与汇报材料、实验代码、已取得的样例数据、历史模型输出、评分与审计记录，以及本地收录的第三方参考实现。这里的“完整”指保留项目内容与研究过程；凭据、Git 内部数据、可再生成的缓存与依赖目录按安全导出规则排除。具体文件及排除项见 [BACKUP_MANIFEST.json](BACKUP_MANIFEST.json) 与 [BACKUP_EXCLUSIONS.json](BACKUP_EXCLUSIONS.json)，第三方来源见 [THIRD_PARTY_SOURCES.json](THIRD_PARTY_SOURCES.json)。

**这次上传是完整备份，不是一次新的独立评估，也不表示已经完整复现所列论文。当前默认仍保留初答 A，未启用任何选择性接受修改的候选规则。**

最近更新（2026-11-02）：`fresh_validation40` 与 `spatial40` 均已完成，结果、原始响应、评分和执行审计已保存。本次补齐两轮所用的 320 张原始标记帧及上次备份核验材料，文件清单见 [本次补传清单](output/github_sync_2026-11-02/UPLOAD_MANIFEST.json)。历史首次备份清单仍保留其原有时间和范围。


## 第三方资料与归属

第三方代码、图像、模型、数据及论文保留各自原始归属和许可。没有统一替第三方内容重新授权。许可文件和 README 的许可段落、原仓 URL、读取到的快照提交见 [REFERENCES.md](REFERENCES.md) 与 `THIRD_PARTY_SOURCES.json`。文献链接不等于 PDF 已收录；未找到的独立源码和未重新核验的文献版本均在索引中明确标注。
