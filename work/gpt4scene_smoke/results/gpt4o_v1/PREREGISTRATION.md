# gpt4o_v1 预注册：GPT-4o 上的编号标记 × 帧数

登记日期为 2026 年 11 月 5 日（香港时间）。本文件与 SHA256 在试跑及任何测试集请求之前提交并推送到 `main`。登记后若需修改，另写 `AMENDMENT.md`。

## 数据与输入

- 测试集使用 `baseline_v1` 冻结的 500 道 ScanQA 题、47 个场景，与 `factors_v1` 相同。推理只发送问题和图像，评分时才使用参考答案。
- 必跑四个无 BEV 条件 `M_N_4`、`U_N_4`、`M_N_8`、`U_N_8`，其中 M 保留编号，U 使用 `factors_v1` 已生成的去编号图。可选 `M_B_4` 保留编号并加入 BEV。
- 使用 `factors_v1.images_for` 与相同的 P 提示构造，测试集提示文本、图像顺序及图像文件字节与 `factors_v1` 的对应条件一致。
- 使用 Chat Completions 的固定快照 `gpt-4o-2024-08-06`。参数为 `temperature=0`、`top_p=1`、`max_tokens=256`、`seed=0`。图像以 base64 `image_url` 发送，`detail="high"`。保存返回的 `model`、`system_fingerprint`、usage 和完整返回文本。

## 假设与分析

- H1（主假设）：4 帧下 `M_N_4` 与 `U_N_4` 的严格 EM 有差异。报告 M − U 的逐题配对差、1,000 次配对 bootstrap 95% 区间（种子 0）和双侧精确 McNemar 检验，α=0.05。
- H2：对 8 帧的 `M_N_8` 与 `U_N_8` 做相同分析。H1 与 H2 组成同一个 Holm 校正族。
- H3：合并 `factors_v1` 中 Qwen 同题同条件的四组响应，拟合按题聚类的逻辑 GEE `正确 ~ 模型 × 编号 × 帧数`，使用可交换工作相关结构和稳健标准误。以 Qwen、去编号、4 帧为基准，主要报告 4 帧下的模型 × 编号交互 OR、95% 区间和双侧 p 值。三重交互反映该项从 4 帧到 8 帧的变化。
- 次要指标为 ROUGE-L、CIDEr、BLEU、METEOR、上游官方 EM@1 和修正版 EM@1，沿用 `factors_v1` 及其上游评分实现。单列 ROUGE-L 和 CIDEr 的编号配对差，并报告 GPT-4o 与 Qwen 在共同题集上的逐条件比较。
- `transport_failure` 从涉及该条件的配对比较中排除并写入 `exclusions.json`。GEE 使用两模型四条件都成功的题。

## 阶段与预算

1. 从 `improve_v1` 开发集选 5 题，以全部四个必跑条件做 20 次试跑。开发集缺少去编号帧时，使用 `factors_v1.make_unmarked_p_image` 生成。只有 20 格都成功、能解析答案且由实测 usage 外推的两阶段测试集成本不超过 11 美元时，才进入测试集。每个条件用其平均实测费用乘以 500，再求和。记录于 `PILOT.md`。
2. 测试阶段先跑 4 帧的一对，再跑 8 帧的一对。各阶段内按题相邻交替排队发送两个条件，并发 4。遇到 429 或 5xx 指数退避，最多重试 6 次。未成功的格记为 `transport_failure`，所有失败和中断记录保留。各阶段完成后写 checkpoint 并提交结果。
3. 两个必跑阶段都完成且累计花费不超过 10 美元时，才可开始 500 道题的 `M_B_4`。

计价使用输入 2.50 美元/百万 token、输出 10.00 美元/百万 token。累计费用按 API 返回 usage 计入 `budget_ledger.json`，包括试跑。发出请求前保留在途请求的费用上界，达到 12 美元即停止派发，写入 `PAUSE_NOTE.md` 并保留断点。
