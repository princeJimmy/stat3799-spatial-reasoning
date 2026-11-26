# 研究过程与历史备份

下面三节是 2026-11-25 从根 README 原样迁出的，只修正了因移动而失效的相对链接（见文末）。文中说的“上面的当前状态”“实验索引”，指的是原来的 README；现在分别见[根 README](../README.md)和[实验总索引](../work/gpt4scene_smoke/results/README.md)。

另有一份 [2026-11-02 的早期审计快照](../work/gpt4scene_smoke/analysis/)，由同目录的 [audit.py](../work/gpt4scene_smoke/analysis/audit.py) 生成，只覆盖当时的 ScanQA 实验。其中“尚无完整验证集结果”等说法已被后来的实验更新，快照本身保持原样。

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
| `fresh_validation40/` | **已完成**：40 题、20 个新场景。A/D/E 为 19/40、13/40、11/40；`increase_new_visible` 为 18/40，未超过 A，两项预注册假设均不支持。102 次请求，18 次传输失败，另有 18 格因初答失败阻塞，未重试；原分母与失败均保留。见 [逐题报告](../work/gpt4scene_smoke/results/fresh_validation40/paired_results.txt) |
| `spatial40/` | **已完成**：40 道非计数空间关系题、20 个新场景。A/R/S 宽松评分为 15/40、14/40、15/40，严格评分为 9/40、7/40、9/40；两项预注册假设均不支持。130 次请求尝试含 10 次自动重试，119 格 `ok`、Q31_R 网络失败；三组均返回的 39 题宽松评分均为 14/39。见 [逐题报告](../work/gpt4scene_smoke/results/spatial40/paired_results.txt) |
| `baseline_v1/` | 500 题分层测试集（47 场景）+ 100 题重复：A 22.2%、P 25.8% 严格 EM（p=0.036）。**以 `resume_20261102_01/final/README.md` 为准**；目录顶层 README 是中断时的旧快照 |
| `improve_v1/` | 200 题开发集选出 few-shot＋后处理（S2_post），500 题测试 25.8%→27.0%，差值 95%CI −1.2 至 +3.6，不显著 |
| `analysis_v2/` | 参考一致性上限（模型单参考 EM 已与标注者间一致性持平；上游 EM@1 对数字答案恒判 0）；测试集去 BEV +1.2、16 帧 +0.6，均不显著；开发集思考模式 −2.0 |

最新解释见 [fresh40 结论](../work/gpt4scene_smoke/results/fresh_validation40/FINDINGS.txt) 与 [spatial40 结论](../work/gpt4scene_smoke/results/spatial40/FINDINGS.txt)；事后分析均单独标注。狭窄的“净数值增加且存在新增可见对象声明”候选在开发集为 9/20，在 fresh40 新场景为 18/40，低于保留初答的 19/40，开发收益未复现。spatial40 中 R 的宽松净减少 1 题来自网络失败，不能据此归因于成功返回的复核改错。默认仍保留初答 A。历史开发过程见 [修改接受回放](../work/gpt4scene_smoke/results/modification_acceptance/FINDINGS.txt) 与 [全局证据整合](../work/gpt4scene_smoke/results/evidence_integration20/FINDINGS.txt)。

不同轮次的题目、输入、提示与评分版本并不完全相同，不能把各轮分数直接拼成一个统一准确率。数量参考冲突及部分不可解析标记保留；匹配一个冲突参考并没有解决真实数量分歧。历史费用是当时目录价估算与保存用量，不是本次上传或回放的新费用，也不代表当前价格或实际账单。

## 历史备份说明

以下是 10 月 31 日和 11 月 2 日两次备份时写下的说明，原样保留。文中“当前默认仍保留初答 A”等表述只针对当时的复核实验，不代表项目现状。

**2026-11-02 结果更新：** 已追加 [baseline_v1 完整基线汇总](../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md) 与 [improve_v1 开发及测试汇总](../work/gpt4scene_smoke/results/improve_v1/README.md)。`baseline_v1/` 根目录保留历史中断快照，完整 500 题基线以 `resume_20261102_01/final/` 为准。

本次追加包括冻结清单、请求记录、原始响应、逐题评分、token/耗时记录和统计报告。原始及缩放图片、第三方依赖和下载缓存未重复上传；来源、图像路径及哈希保留在各结果目录的清单中。

本仓库保存毕业设计当前工作目录的完整项目备份：研究与汇报材料、实验代码、已取得的样例数据、历史模型输出、评分与审计记录，以及本地收录的第三方参考实现。这里的“完整”指保留项目内容与研究过程；凭据、Git 内部数据、可再生成的缓存与依赖目录按安全导出规则排除。具体文件及排除项见 [BACKUP_MANIFEST.json](../admin/backups/github_backup_2026-10-31/BACKUP_MANIFEST.json) 与 [BACKUP_EXCLUSIONS.json](../admin/backups/github_backup_2026-10-31/BACKUP_EXCLUSIONS.json)，第三方来源见 [THIRD_PARTY_SOURCES.json](../THIRD_PARTY_SOURCES.json)。

**这次上传是完整备份，不是一次新的独立评估，也不表示已经完整复现所列论文。当前默认仍保留初答 A，未启用任何选择性接受修改的候选规则。**

最近更新（2026-11-02）：`fresh_validation40` 与 `spatial40` 均已完成，结果、原始响应、评分和执行审计已保存。本次补齐两轮所用的 320 张原始标记帧及上次备份核验材料，文件清单见 [本次补传清单](../admin/backups/github_sync_2026-11-02/UPLOAD_MANIFEST.json)。历史首次备份清单仍保留其原有时间和范围。

## 迁出时修正的相对链接

| 原相对链接 | 迁出后的相对链接 |
| --- | --- |
| `work/gpt4scene_smoke/results/fresh_validation40/paired_results.txt` | `../work/gpt4scene_smoke/results/fresh_validation40/paired_results.txt` |
| `work/gpt4scene_smoke/results/spatial40/paired_results.txt` | `../work/gpt4scene_smoke/results/spatial40/paired_results.txt` |
| `work/gpt4scene_smoke/results/fresh_validation40/FINDINGS.txt` | `../work/gpt4scene_smoke/results/fresh_validation40/FINDINGS.txt` |
| `work/gpt4scene_smoke/results/spatial40/FINDINGS.txt` | `../work/gpt4scene_smoke/results/spatial40/FINDINGS.txt` |
| `work/gpt4scene_smoke/results/modification_acceptance/FINDINGS.txt` | `../work/gpt4scene_smoke/results/modification_acceptance/FINDINGS.txt` |
| `work/gpt4scene_smoke/results/evidence_integration20/FINDINGS.txt` | `../work/gpt4scene_smoke/results/evidence_integration20/FINDINGS.txt` |
| `work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md` | `../work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md` |
| `work/gpt4scene_smoke/results/improve_v1/README.md` | `../work/gpt4scene_smoke/results/improve_v1/README.md` |
| `BACKUP_MANIFEST.json` | `../admin/backups/github_backup_2026-10-31/BACKUP_MANIFEST.json` |
| `BACKUP_EXCLUSIONS.json` | `../admin/backups/github_backup_2026-10-31/BACKUP_EXCLUSIONS.json` |
| `THIRD_PARTY_SOURCES.json` | `../THIRD_PARTY_SOURCES.json` |
| `output/github_sync_2026-11-02/UPLOAD_MANIFEST.json` | `../admin/backups/github_sync_2026-11-02/UPLOAD_MANIFEST.json` |
