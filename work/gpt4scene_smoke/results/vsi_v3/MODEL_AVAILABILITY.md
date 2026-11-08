# 第 0 步：模型可用性检查

日期：2026-11-08（Asia/Hong_Kong）。本记录不是正式实验预注册或实验结果。

## 官方资料与端点实际状态

阿里云的 [2025-08-13 发布公告](https://www.alibabacloud.com/en/notice/model_studio_update_of_qwenvlmaxlatest_55b?_p_lc=1) 记载 `qwen-vl-max-2025-08-13`，当时说明上下文为 128,000 tokens。它是本次查到的最新日期版本。

[模型部署文档](https://help.aliyun.com/en/model-studio/model-deployment-api-reference) 仍列有该日期版本，但该页面涉及专属部署，不能据此认定现有按量付费端点已获得访问权限。本次没有创建部署、订阅服务或改变端点。

[视觉理解文档](https://help.aliyun.com/en/model-studio/vision) 说明 Base64 多图输入最多 250 张，并同时受上下文限制。这只支持进行 32 图能力检查，不能代替对指定模型的实际验证。

在既有北京工作空间端点执行只读 `GET /models`，HTTP 200，返回列表中没有任何 `qwen-vl-max` 型号。完整 ID 列表、检查时间与状态保存在 `model_catalog_check.json`；该操作没有发送推理请求。

当前官方价格页没有找到该型号的有效价目。因此本阶段不把历史或其他模型价格当成已确认价格。每次能力检查保留 ¥1 预留；现有预算引擎在派发前计入预留，仍执行 ¥30 总上限。没有据此计算正式实验费用。

## 冻结输入与参数

仅使用 vsi_v2 冻结试跑清单的 `pilot_M_N_32_scene0144_00_4890` 对应题目。复用其完整提示词、32 张图片、顺序及文件字节。未打开任何参考答案文件。

请求参数为 `temperature=0, top_p=1, max_tokens=256`，仅更换模型；未传 `enable_thinking`。这一省略是对经典 qwen-vl-max 的调用选择；由于访问失败，尚不能由本次响应判断它是否接受该参数。

`MODEL_CHECK_PLAN.json` 与 `MODEL_CHECK_PLAN.sha256.json` 在调用前冻结。计划包含能力检查代码、测试、原 vsi_v2 冻结源文件及输入的哈希；私有计划中的原提示词留在忽略的 `local_data/`。所有请求开始前再次检查源文件和图片 SHA256。复用 `analysis_v2_experiment.Client` 的请求构造、尝试记录、有限重试和计费预留机制。

## 两次能力检查

1. 固定版本 `qwen-vl-max-2025-08-13`：HTTP 403，`access_denied`，错误原文 `Access denied`。请求 ID：`5bfdeeb1-3a47-951f-8bda-d03598544146`。收到错误后触发访问熔断，没有重发。
2. 由于固定版本未获得访问权限，按用户允许的别名后备方案检查 `qwen-vl-max`：HTTP 404，`model_not_found`，错误原文 `Model not exist.`。请求 ID：`2d854a5a-b3dc-9be6-b33d-dc4af9e07142`。没有重发。

两条请求都上传了完整 32 图输入，但均未得到完成响应、返回的 `model` 或 usage。不能判断图像是否被模型接受、截断或处理，也不能以此判断编号效应。未尝试其他模型或更少帧数。

注意：固定版本的包装器摘要显示 `status=not_started`，这是旧请求引擎在 403 熔断后终止等待重试的返回值，**不代表未发请求**。其 `attempt_start` 和 `attempt` 已完整落盘，实际状态以 attempt 文件的 HTTP 403 / transport_failure 为准；`MODEL_CHECK_STOP.json` 按尝试记录统计为已发出一次、已收到错误，计费预留未释放。原摘要和尝试文件均未覆盖。随后仅调用原引擎的 `finish`，由已有 403 attempt 派生新增的终结 response 文件，未发送网络请求；见 `MODEL_CHECK_FINALIZATION.json`。现在两个检查格均为终结失败，后续读取检查点会跳过它们。

## 停止状态

能力检查请求 2 次，重试 0 次，未完成尝试 0 次，正式请求 0 次。两次错误均无 usage，实际收费未知，保守预留合计 ¥2。未启动后台任务，也未进入 40 格试跑或 2,280 格正式实验。

需要先确认 `qwen-vl-max` 在指定北京工作空间的可用模型名或访问权限。模型未确认前，不提交虚构的模型版本预注册、不生成准确率或假设检验结果。
