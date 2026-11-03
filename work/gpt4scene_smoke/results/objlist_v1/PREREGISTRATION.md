# objlist_v1 预注册：3D 物体清单作为文字证据

冻结日期：2026-11-03（Asia/Hong_Kong）。本文件、`object_lists.json` 与 `objlist_v1.py` 在任何 objlist_v1 模型调用之前提交到 main。
运行代码须记录本文件、清单与相关源码的 SHA256；任一改动后拒绝继续。

## 1. 问题

前两部分显示：零样本下，复核、提示对齐、思考模式都没有提升，只有输入组织方式有效；主要错误是漏数、认错物体和空间关系。
本实验检验：在 GPT4Scene 式输入上，加入模型本身没有的显式 3D 物体信息（Mask3D 预测的类别与 3D 位置），能否提升 ScanQA 准确率。

## 2. 数据（均已冻结，不新抽样）

- 开发集：improve_v1 的 200 题（23 个场景），所有选择只在这里做。
- 测试集：baseline_v1 的 500 题（47 个场景），只在第 5 节规定的条件上各跑一次。
- 清单：`object_lists.json`，规则见 `ID_ALIGNMENT.md`（前 100 个实例、去 ceiling/floor/wall、同类且中心 < 0.25 m 去重）。构建时未读取任何参考答案。

## 3. 条件（模型与生成参数同配置 P：qwen3-vl-plus，temperature 0，top_p 1，enable_thinking false，max_tokens 256）

| 名称 | 图像输入 | 清单 | 其他 |
|---|---|---|---|
| L1 | P：BEV + 32 帧，512 px | 类别 + 中心 + 尺寸 | 无 |
| L2 | P | 只有类别 | 无 |
| L3 | 16 帧，去掉 BEV | 类别 + 中心 + 尺寸 | 无 |
| L4 | P | 类别 + 中心 + 尺寸 | improve_v1 的 S2 few-shot 前缀，再用 S1 后处理 |

提示 = `objlist_v1.with_list(原提示, 清单, coords)`；原提示对 L1–L3 为 `baseline_v1.prompt(case,'P')`，对 L4 为 `improve_v1_experiment.make_prompt(case, S2 spec)`。图像顺序与内容沿用已有清单：开发集 `improve_v1/ablation_inputs/<scene>.json`（P、frames16），测试集 baseline_v1 `input_manifest.json` 的 P 与 analysis_v2 测试计划中的 frames16；L3 用 `objlist_v1.images_for(..., drop_bev=True)` 去掉 BEV。
对照不重跑：开发集 P0、S2 用 improve_v1 已有结果；测试集 P 用 baseline_v1，S2_post 用 improve_v1 最终测试结果。

## 4. 开发集选择规则（不得事后更改）

- 运行 L1、L2、L3、L4 各 200 题，共 800 次调用。L1–L3 以原始输出评分，L4 以 S1 后处理后评分。
- 在四者都成功返回的共同题目上比较，主指标严格 EM；并列依次比较 refined EM、官方 EM@1、平均输入 token 更少者。
- 选出唯一的 `selected`。不做额外调参轮次。
- 同时报告各条件相对开发集 P0 的配对差、按题型（improve_v1 分类）结果与平均输入 token。

## 5. 测试集运行（各一次）

- `selected` 在 500 题测试集上运行一次。
- 若 `selected` 不是 L3，另把 L3 在测试集上运行一次，作为效率的次要分析（不用于替换 `selected`）。
- 测试运行前冻结 `selected`、提示哈希与请求计划。

## 6. 假设与指标

- **H1（主）**：`selected` 相对 baseline_v1 的 P，测试集严格 EM 配对差 > 0，且 McNemar 精确双侧 p < 0.05，判为“支持”；差值 > 0 但不显著记为“方向一致、未达显著”；否则“不支持”。
- **次要**：官方 EM@1、参考同清洗的 EM@1、refined EM、ROUGE-L、CIDEr、BLEU、METEOR（1000 次配对 bootstrap 95% CI，种子 0）；按题型分列，计数题另报 count_v2；相对 improve_v1 最终 S2_post 的配对比较；L3 相对 P 的配对差与输入 token。
- 已知 EM 接近标注者一致性上限（analysis_v2），因此即使 EM 不显著，也会报告 ROUGE-L 与 CIDEr 的方向；但主判定只按 H1。

## 7. 运行规则

- 链路失败沿用 improve_v1：最多 3 次重试（1、2、4 秒退避），所有尝试保留；最终失败在配对比较中按题排除并单列，不计为答错。
- 费用估算超过 30 元先停止。按 improve_v1 用量，每 500 题约 4 元，本实验预计 ≤ 1800 次调用。
- 不改旧结果文件；新结果全部放在 `results/objlist_v1/`。

## 8. 局限

清单类别为预测而非真值；编号对应只核查了 2 个场景；只覆盖前 100 个实例；图上画出的编号是清单子集；去重规则是固定启发式；单一 API 模型、500 题子集。
