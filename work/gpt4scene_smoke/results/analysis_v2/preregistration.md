# analysis_v2 第2、3步：调用前预注册

日期：2026-11-02（Asia/Hong_Kong）。第1步参考一致性上限已在 origin/analysis-v2 离线完成，本轮只读取并保持原文件，不重算。第0步历史复现脚本已逐字新增提交557ef996e4e28ac32a0fdf9c07e7fd5234ea8b19，且未发起新模型调用。

## 目的与使用边界

第2步在固定500题测试集上，仅用于确认先前 improve_v1 开发集消融，不参与最终方案更换、提示选择、few-shot选择或后处理选择。既有最终方案 S2_post、final_selected.json 和历史结果保持不变。第3步思考模式只在原200题开发集上运行，不在500题测试集上运行。

## 固定样本与输入

- 测试集：results/baseline_v1/eval_set.json 的原500题/47场景，SHA256=879a7840c1745d61d9c32535aaa8d7cef1b8cf5ca79c68e05ef3b3d591973832。P比较源为 results/baseline_v1/resume_20261102_01/final 完整500条保存输出，不使用中断的旧根目录成绩。
- 开发集：results/improve_v1/dev_set.json 的原200题/23场景，SHA256=a0f5a6b1359d22e4505579f1d0e7f2b8e15a5b56eb0e794bb74b87c245d73d1d。P0比较源为 improve_v1 保存的200条 dev_P0 响应。
- no_bev：保留 P 的32张作者索引帧、移除BEV；不改变其顺序、分辨率、JPEG编码、提示或生成设置。
- frames16：从上述32帧用与原 run.select_frames 相同的端点包含式 round(i*(32-1)/(16-1)) 均匀取16帧，保留同一BEV且顺序为BEV、16帧、题目文本。
- 两项测试消融均为0-shot，无题型提示和无后处理。重用原512像素最长边、NEAREST、JPEG95缓存；逐文件核对原冻结图像SHA256。
- 提示逐字等于原P/P0提示，模型qwen3-vl-plus、北京原端点，temperature=0、top_p=1、max_tokens=256。模型别名的服务端版本与硬件无法冻结，记录返回模型和响应ID。
- 随机种子0用于样本顺序和bootstrap；不额外添加历史P/P0未发送的API seed字段，保持请求生成参数一致。

## 思考模式

仅将开发集P0的 enable_thinking=False 改为True；图像、顺序、提示和其他生成设置不变。用户在获悉费用情景后回复“你直接开始吧”，没有明确批准额外4096-token限制，因此不发送thinking_budget，也不将其默认为4096。max_tokens保持256；官方说明此参数不包含思维链，因而暂不增加最终回答上限。完整保存 reasoning_content、最终 content、原始响应、usage及reasoning token细项（若服务返回）。只评价最终 content，不用思考文字提取或补写答案。

## 调用与预算

各阶段清单、题目ID、提示/图像哈希、生成设置、旧数据及新代码哈希在调用前冻结到 test_request_plan.json（1000格）及 thinking_request_plan.json（200格）并提交。并发上限12，与原 improve_v1 一致。最多4次尝试，退避1/2/4秒，连接/读取超时20/180秒；可重试HTTP403/408/409/429/500/502/503/504或网络异常；Arrearage、AccessDenied.Unpurchased触发账户熔断。已有已终结响应不重复调用；有dispatch记录但无完成记录的尝试停止核查，不静默重发。

本轮analysis_v2预算为30元；历史baseline/improve费用单列，不重标为新增费用。官方北京输入≤32K未缓存目录价：输入1元/百万tokens、输出10元/百万tokens。新请求输入保守上界8000tokens；no_bev/frames16的单尝试预留0.01056元。未设思考限制时，将官方默认最大思维链81920用于单次最坏预留：thinking单尝试0.82976元。

采用滚动结算：完整usage返回则按其实际标价结算并释放剩余预留；失败或usage不明的尝试保持原最坏上界；在途尝试保持最坏上界。已知费用+未知尝试保守预留+在途最坏预留不得超过30元；任何新尝试使该值超额就停止并询问用户，不暗中提高预算。记录每次原始预留、已知结算及不明余额。目录价估算不等于账单，失败实际扣费未知。

根据原开发集实测输入，测试两项预计约4.8–5元；开发200题思考若每题平均1000/4000/8000/16000思考tokens，整轮分别约8.3/14.3/22.3/38.3元（仅情景、未实测、未含未知失败费用）。30元限制仍生效；不把全任务最坏token情景当成获批预算。

## 指标与配对分析

主指标为原上游官方 ROUGE-L、CIDEr 及独立的严格规范化EM；同时报告全套官方 ScanQA 指标（BLEU1–4、METEOR、ROUGE-L、CIDEr、原官方EM@1和refined EM）。不修改上游评分源码，不用新结果换最终方案。

额外并列报告修正版EM@1：预测保留原官方预测预处理后执行clean_answer，原始参考也逐条执行相同clean_answer，再做精确匹配；该新增诊断不替换原官方EM@1。严格EM仍使用原 run.score_answer，refined EM仍为原官方算法。

每项消融分别与同题P配对；thinking与同题开发P0配对。链路失败单独记录，排除准确率分母，不当成答错或人工补答。完整报告计划数、成功数、配对成功交集、排除题ID及按新题型分层的分母。成功返回的空最终答案属于可评价的失败回答，保留为0，不归入网络失败。

用 improve_v1_rules.classify 的冻结新题型分列所有点指标、严格/refined EM McNemar与平均输入token。总体进行1000次题目级配对bootstrap，种子0，共用相同抽样索引，给出各条件指标及差值的百分位95%CI；CIDEr在每个重采样语料中重新计算IDF，不能固定原语料IDF。严格EM、refined EM使用精确双侧McNemar，另可将修正版EM的检验单列。题目级CI不是场景级CI；不将相关同场景问题当作独立场景数。不根据显著性或结果挑选评分、样本、输出或参数。

## 结果与事实总结

所有新结果写 results/analysis_v2/，原目录和第1步不改。README.md不超过一页，只陈述第2、3步结果、分母、限制和本轮实际已知用量/费用及未知失败扣费。执行结束提交并推送analysis-v2。若预算/账户/孤立dispatch阻止完成，保留全部记录并报告未完成数量。

官方参数与目录价核查：
- https://help.aliyun.com/zh/model-studio/qwen3-vl-plus
- https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions
