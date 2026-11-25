# 实验进度与历史

**没有任何任务的完整验证集评测结果。** ScanQA本地标注4,675题，实际仅50道不同题、23个场景。keyframe20和evidence_integration20各20题的冻结小实验已经完整结束，不等于完整验证集结束。

## 实际付费/HTTP模型实验

单样例在 `results/scanqa_scene0011_00_q0/predictions.jsonl` 保留8条请求记录：7条HTTP403、1条成功brown。前7条无模型回答，不并入能力准确率。该文件未记录每次调用日期，日期为**未知**，不能根据文件最后修改时间逐次推定；成功结果在paired10中复用，确定发生在paired10冻结之前。

下表将UTC日志换算成香港时间。日期与某些展示文字不同的地方以ISO时间为准。结束时间有逐条finished_at即取最大值，没有记录则写未知。

| 实验 | 开始（香港时间） | 结束（香港时间） | 配置与规模 | 全量/子集 | 完成情况 | 来源 |
| --- | --- | --- | --- | --- | --- | --- |
| paired10 | 2026-10-17T01:42:36.756376+08:00 | 2026-10-17T01:43:05.833493+08:00 | 10题×A/B，8帧，B加BEV；19新增+1复用 | 子集 | 20/20终态；HTTP全部成功 | `results/paired10/plan.json`、`ledger.json`、`comparison.json` |
| count_diagnostic12 | 2026-10-19T23:46:09.758509+08:00 | 2026-10-19T23:51:26.327846+08:00 | 3题×256/512格×direct/evidence；12次 | 子集 | 12/12终态；HTTP全部成功 | `results/count_diagnostic12/plan.json`、`ledger.json`、`comparison.json` |
| object_verify15 | 2026-10-20T00:09:12.941932+08:00 | 2026-10-20T00:13:27.300686+08:00 | 12个指定ID观察+3次无ID扫描；非场景问答准确率 | 子集 | 15/15终态；HTTP全部成功 | `results/object_verify15/plan.json`、`ledger.json`、`analysis.json` |
| keyframe20 | 2026-10-23T22:20:56.057372+08:00 | 2026-10-23T22:27:31.967508+08:00 | 20新题/10新场景×A/B/C；60次 | 子集 | 60/60终态；HTTP全部成功 | `results/keyframe20/plan.json`、`ledger.json`、`comparison.json` |
| evidence_integration20 | 2026-10-24T00:13:12.199512+08:00 | 2026-10-24T00:23:40.492418+08:00 | 另20新题/10新场景×A/C/D；60次 | 子集 | 60/60终态；HTTP全部成功 | `results/evidence_integration20/plan.json`、`ledger.json`、`comparison.json` |

HTTP成功只说明服务返回正常。count_diagnostic的六条枚举未通过冻结格式校验；object_verify的1/12核验和3/3扫描未通过schema。它们都不是“请求没跑完”，也不代表结果可用。

## 离线开发、诊断与人工记录

| 记录 | 日期 | 实际状态 | 来源 |
| --- | --- | --- | --- |
| count_diagnostic12 supplemental | 2026-10-19T23:48:51.709767+08:00 | 仅兼容Frame前缀，6/6证据输出变为可解析，resolved仍0；零新增调用 | results/count_diagnostic12/protocol_deviation.json |
| protocol_revision_v2 | 2026-10-20T00:53:00.778071+08:00 | 19/19固定合成分支；最新99/99离线测试；零VLM调用。真实支持登记表为空，人工仅1份草稿、0份完成记录 | results/protocol_revision_v2/revision_status.json |
| keyframe20事后参考诊断 | 未知（无独立时间戳） | A/B/C数字匹配10/20、10/20、9/20；原主分7/7/6不改；零新增调用 | results/keyframe20/posthoc_reference_audit.json |
| evidence_integration20/development | 2026-10-24T00:12:31.830155+08:00 | 用旧keyframe20离线检查新提示/字段，不是新D在旧题的真实预测 | results/evidence_integration20/development/ |
| modification_acceptance | 2026-10-24T01:41:22.358036+08:00 | 8条接受规则在已知结果的20题上事后回放，7例开发包；0新API、0新独立测试、未部署候选 | results/modification_acceptance/replay_results.json |

## 已有变化及分数记录

同一批/同一指标内比较如下；跨批次或评分变化不能解释为改进。

| 变动 | 批次 | 原始分数 | 边界 |
| --- | --- | --- | --- |
| 加BEV | paired10 | 4/10 → 3/10 | 0纠正、1改错，token+55.1% |
| 256→512格直接计数 | count_diagnostic12 | 0/3 → 1/3 | 同时是保守UNKNOWN协议；不与其他提示的旧结果直接比较 |
| 直接答→证据枚举 | count_diagnostic12 | C1 0/3、C2 0/3；C3 1/3、C4 0/3 | 6条枚举主解析失败，事后兼容后仍无resolved总数 |
| 同拼图再次检查 | keyframe20 | 7/20 → 7/20 | 0纠正、0改错 |
| 追加原图复核 | keyframe20 | 7/20 → 6/20 | 1纠正、2改错 |
| 原图C→全局整合D | evidence_integration20 | 4/20 → 7/20 | 共享A仍7/20；D对A4纠正4改错 |
| 事后接受规则 | modification_acceptance | 见下表 | 开发回放，无新增泛化证据 |

| 事后回放规则 | 正确/20 | 无已解析参考冲突正确/14 | 纠正/改错（对A） |
| --- | --- | --- | --- |
| 始终保留A | 7/20 | 6/14 | 0/0 |
| 始终采用D | 7/20 | 5/14 | 4/4 |
| 字段检查通过才接受 | 7/20 | 5/14 | 3/3 |
| 声明规则检查通过才接受 | 9/20 | 7/14 | 4/2 |
| 字段与声明规则均通过 | 8/20 | 6/14 | 3/2 |
| C与D答案一致才接受 | 5/20 | 5/14 | 1/3 |
| 仅接受有新增可见声明的数值增加 | 9/20 | 8/14 | 2/0 |
| 拒绝全部数值减数（偏差对照） | 11/20 | 8/14 | 4/0 |

所有候选回放已看过模型输出与分数，不能作为盲测或新实验次数。根git没有commit可追踪，未用mtime重建虚构实验；各轮源码/数据哈希保存在冻结manifest中。论文参考模型权重及其他文献仓库的测试fixtures也没有计为本项目运行。

## 结果文件覆盖

| 结果目录 | 文件数 | 归属 |
| --- | --- | --- |
| count_diagnostic12 | 36 | 真实模型记录及派生文件 |
| evidence_integration20 | 89 | 真实模型记录及派生文件 |
| keyframe20 | 88 | 真实模型记录及派生文件 |
| modification_acceptance | 16 | 离线/人工/元数据 |
| object_verify15 | 42 | 真实模型记录及派生文件 |
| paired10 | 29 | 真实模型记录及派生文件 |
| protocol_revision_v2 | 69 | 离线/人工/元数据 |
| scanqa_scene0011_00_q0 | 9 | 真实模型记录及派生文件 |

完整目录清单、文件大小见 `result_file_inventory.json`，审计前SHA256见 `input_manifest.json`。同一回答在ledger、comparison、xlsx、报告中多份出现只算一次；不把请求JSON、图片、preflight合成输出或离线测试当新调用。
