# GPT-4o 的 VSI-Bench 基线、度量路由器与编号实验

2026-11-22，按修订二在同一道开发题 4386 的同一组 32 张图上重做一次探测。加上仅输出数字的要求后，模型完整回答为 `Two`。冻结的 Kimi 数值解析器无法从该首词解析数值，触发用户指定的停止条件。定价试跑、开发校准与留出集均为 0 次请求，未读取参考答案，未评分。

| 探测协议 | 完整回答 | HTTP | 输入 / 输出 tokens | 数值能否解析 | 用量估价（美元） |
|---|---|---:|---:|---|---:|
| 原协议 | `Two chairs.` | 200 | 8,196 / 3 | 否 | 0.020520 |
| 备用数值协议 | `Two` | 200 | 8,214 / 1 | 否 | 0.020545 |

两次均返回 `gpt-4o-2024-08-06`，system_fingerprint 为 `fp_cc22cd67d5`，finish_reason 为 `stop`。备用探测总输入位于预设的 [8,128, 8,435] 区间。服务端未单列图像 tokens。两次请求均无自动重试。累计已知用量估价 **$0.041065**，未知及在途预留均为 $0。缓存命中的输入按全价估算。

[修订二](revision_2/AMENDMENT.md) 于备用请求派发前在提交 `0a5706b2f` 推送到 main。两次探测各自保留请求体哈希和回执。见[原探测](MODEL_CHECK.json)、[备用探测](revision_2/MODEL_CHECK.json) 和[本次停止记录](revision_2/STOP_probe.json)。

在首个请求之前，已将 69 分的口径写入 [修订说明](AMENDMENT.md) 和 [编号分析修订稿](revision_1/NUMBERING_DRAFT.md)，并于提交 `8ef64fe3c` 推送到 main。B 的 69 分指 VSI-B 570 题 R_G32 的逐题平均（0–100），官方按任务平均仅作描述。目前 B 尚未达到正式预注册时点。

| 题目集 | 题数 | 看图 | 带编号 | 同图附清单 |
|---|---:|---:|---:|---:|
| 开发集 | 570 | 570 | 570 | 108 |
| 留出第一批 | 483 | 483 | — | 69 |
| 留出第二批 | 202 | 202 | — | 76 |

2,078 个条件格已登记题号、顺序、图片及请求哈希。离线核对了 4,192 张不同路径的图像、3,935 条历史千问请求体，并重建了原协议和数值题备用协议共 4,156 个 GPT-4o 请求体。审计明细见 [REQUEST_INPUT_AUDIT.json](REQUEST_INPUT_AUDIT.json) 和 [请求清单](request_manifest.json)。

按 ScanQA 实测每帧 255 个输入 tokens 估价，A 启用尺寸清单约 $23.72，不启用约 $19.66；B 另需约 $20.98。估价按 10 格定价试跑复用于校准、B 复用 A 的 122 个看图结果计算。计费假设和各条件单价见 [成本估算](COST_ESTIMATE.md)。

[校准计划](CALIBRATION_PLAN.md)、[A 预注册草稿](PREREGISTRATION_DRAFT.md)、[B 分析草稿](NUMBERING_DRAFT.md) 和 [代码与输入哈希](freeze.json) 已落盘。正式预注册依次在开发校准冻结后、A 报告推送后生成。阶段二先报告 A，再在剩余可用预算达到 $22 时启动 B。

**复现。** 在 work/gpt4scene_smoke 下使用本项目带有 numpy、Pillow、requests、pyarrow、pytest 的 Python 环境。离线重建入口为 `python -B gpt4o_vsi_v1_inputs.py prepare`，工作流冻结入口为 `python -B gpt4o_vsi_v1_workflow.py prepare`，回归测试入口为 `python -B gpt4o_vsi_v1_tests.py`。输入图像与历史请求须位于来源清单指定的位置。阶段一的历史运行入口为 `python -B gpt4o_vsi_v1_workflow.py launch --stage A --key-ready` 和 `python -B gpt4o_vsi_v1_workflow.py launch --stage B --key-ready`。运行器在用户电脑上以 nohup 与 caffeinate 保持运行。

**离线准备记录。** 首次生成估价时，浮点数精确比较将每帧约 255 的历史均值误判为不同，程序在发出任何请求前退出。修正为数值容差比较后重新生成，实验清单与定价标准均沿用原计划。


备用探测停止后，全库 93 个模块的 746 项离线测试通过。原探测回执推送曾因连接超时而重试，其后已同步到 main。
