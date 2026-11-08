# 最新模型选择：qwen3.6-plus-2026-04-02

2026-11-08（Asia/Hong_Kong）。本轮按用户的新候选顺序，只试探了第一候选；它通过全部 a–d 条件，因此立即停止，没有调用后面三个模型。选择只依据这些兼容条件和预定优先顺序，未查看任何题目得分，也未读取 ground_truth。

| 顺序 | 候选 | a：200、完整32图及用量 | b：可解析 | c：关闭思考、无推理内容 | d：temperature=0、top_p=1 | 结论 |
|---:|---|---|---|---|---|---|
| 1 | qwen3.6-plus-2026-04-02 | 通过；HTTP200，图像6208 tokens | 通过；原数值解析函数可解析 | 通过；enable_thinking=false，无非空推理字段 | 通过；两个参数原值发送，API接受 | 选中 |
| 2 | kimi-k2.5 | 未试探 | 未试探 | 未试探 | 未试探 | 首个候选已通过，停止 |
| 3 | qwen3.5-plus-2026-04-20 | 未试探 | 未试探 | 未试探 | 未试探 | 首个候选已通过，停止 |
| 4 | qwen3.5-397b-a17b | 未试探 | 未试探 | 未试探 | 未试探 | 首个候选已通过，停止 |

使用同一试跑题 `pilot_M_N_32_scene0144_00_4890`，原提示、32张原文件及顺序与vsi_v2逐字节一致。每图512×384；按阿里云[视觉token公式](https://help.aliyun.com/zh/model-studio/vision/)为194 tokens，32图合计6208，实际usage.image_tokens正好6208。总输入6265（图像6208＋文本57），输出4，finish_reason=stop。返回model为 `qwen3.6-plus-2026-04-02`。这核对的是API接收和计量，没有据此声称模型在语义上充分利用了每一帧。

请求显式发送 `temperature=0, top_p=1, max_tokens=256, enable_thinking=false`。[百炼兼容接口文档](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)支持该系列关闭思考及所用采样范围；本次响应没有推理内容或正的推理token计数，也没有参数错误。服务不回显内部实际采样参数，不能额外验证服务内部实现。Kimi在当前百炼接口的关闭方式按[百炼Kimi文档](https://help.aliyun.com/zh/model-studio/kimi-api)同样预设enable_thinking=false，但本次未调用Kimi。

本轮新增试探1次、重试0次；此前6次错误记录完整保留。按[北京标准价](https://help.aliyun.com/zh/model-studio/model-pricing)（输入¥2、输出¥12／百万tokens），成功试探usage估价¥0.012578；此前未知预留¥6保留，当前合计预算占用¥6.012578／¥30，不等同控制台实际扣款。后续模型名固定为该日期版本，按原40格试跑、2280格正式计划继续；正式调用需先通过原试跑门槛。

本轮详情：[model_selection_round2.json](model_selection_round2.json)、[冻结规则](MODEL_SELECTION_ROUND2_PROTOCOL.json)、[冻结计划](MODEL_SELECTION_ROUND2_PLAN.json)、[预算账本](model_selection_round2/budget_ledger.json)。原请求与所有返回保留在 `model_selection_round2/`；选型没有基于正确率调参。

---

以下为上一轮模型检查原文，完整保留：

# vsi_v3 模型选择：四个候选均未通过可用性检查

2026-11-08（Asia/Hong_Kong）。依据用户新增的固定优先顺序选择模型。**选择依据只有“能否调用”和“预定的优先顺序”，没有查看任何题目的得分，也没有读取 ground_truth。最终未选出模型，按用户第 5 条停止。**

## 模型列表

使用与 vsi_v2 相同的北京工作空间 endpoint 和 `.env` 凭据执行 `GET /models`，返回 HTTP 200、182 个模型 ID，保存于 [available_models.json](available_models.json)，不含 key。

列表没有包含下述四个候选或其日期版本，因此没有可优先选择的已列出固定版本。本轮按用户提供的四个名称实际请求，没有因为列表缺项而直接跳过试探。

## 单次试探结果

所有请求均使用 `pilot_M_N_32_scene0144_00_4890` 的**同一道试跑题、原提示词、完整 32 张图**；文件字节、顺序和 SHA256 与 vsi_v2 冻结输入一致。每个候选仅发送 1 次，按表中顺序串行执行；即使 403 或网络错误在旧引擎里符合重试条件，本轮也不重试。

| 优先级 | 实际请求的模型 | 调用次数 | HTTP | 错误码 | 错误原文 | usage | 返回的 model |
|---:|---|---:|---:|---|---|---|---|
| 1 | qwen2.5-vl-72b-instruct | 1 | 403 | access_denied | Access denied | 未返回 | 未返回 |
| 2 | qwen-vl-max-latest | 1 | 403 | access_denied | Access denied | 未返回 | 未返回 |
| 3 | qwen3-vl-235b-a22b-instruct | 1 | 404 | model_not_found | Model not exist. | 未返回 | 未返回 |
| 4 | qwen3-vl-flash | 1 | 404 | model_not_found | Model not exist. | 未返回 | 未返回 |

接收规则在调用前冻结：HTTP 200、返回答案能被原 VSI 解析函数正常解析、`finish_reason=stop`、没有 API 错误，首个满足条件的候选即被选中并停止试探。检查格式不涉及答案是否正确。四次均在 API 层失败，没有答案可解析，**尚不能验证这些模型的 32 图处理能力**，也不能据此推断它们都不支持 32 张图。

生成参数均为 `temperature=0, top_p=1, max_tokens=256`。两个 Instruct 候选与经典 Qwen-VL-Max 候选省略 `enable_thinking`；`qwen3-vl-flash` 显式设为 `false`，维持非思考运行。阿里云[视觉理解文档](https://help.aliyun.com/zh/model-studio/vision/)说明该系列可通过此参数关闭思考。本轮没有为规避错误修改任何图片、帧数、提示词或 endpoint。

## 预算与保存状态

- 本轮新增 POST 请求 4 次，重试 0 次；此前第 0 步有 2 次失败检查，记录全部保留。因此 vsi_v3 累计为 **6 次试探请求**。
- 六次均没有返回 usage，实际收费未知；每次保留 ¥1，共 **¥6 保守预留**，不是确认支出 ¥6。预算上限仍为 ¥30。新的预算控制在派发前扣除此前 ¥2 预留，未重置额度。
- 当前累计预算见 [model_selection/budget_ledger.json](model_selection/budget_ledger.json)。根目录原 `budget_ledger.json` 是此前两次检查的已冻结记录，原样保留。
- 正式实验请求 **0/2,280**，40 格试跑实验尚未启动；没有后台运行或在途请求。所有四个检查格已保存开始记录、完整 API 错误和终结 response，断点读取会跳过已调用格，不重复收费。
- 尚未选定可用模型，因此没有生成带虚构模型名的正式 `PREREGISTRATION.md`，也未进行评分或改变假设、条件及分析方法。

## 可检查的记录

- [MODEL_SELECTION_PLAN.json](MODEL_SELECTION_PLAN.json) / [SHA256](MODEL_SELECTION_PLAN.sha256.json)：调用前冻结候选顺序、新代码、旧输入来源及图片哈希。
- [model_selection.json](model_selection.json)：逐候选 HTTP 状态、错误、usage、返回 model、解析情况与最终 `selected=null`。
- `model_selection/attempt_starts/`、`model_selection/attempts/`、`model_selection/responses/`：所有开始、返回和终结记录；`outcomes/` 为逐候选摘要。
- 代码只读取已冻结、无参考答案的试跑输入清单；未调用评分函数。离线测试覆盖固定版本优先、403/429/超时不重试、断点不重发、完整 32 图、截断和解析门槛。
- 全量离线测试沿用逐文件隔离方式：56 个测试文件、449 项测试全部通过，详情见 [pytest_summary.json](model_selection/validation/pytest_summary.json)。

下一步需要先在现有工作空间确认候选模型的访问权限或可用名称；本轮没有越过候选范围选择其他模型。
