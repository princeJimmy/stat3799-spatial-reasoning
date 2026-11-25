# 错误分析

## 总体、单位与抽样

失败总体为**110条条件单元**：106条ScanQA问答主指标失败，加4条对象核验/扫描schema失败。同一题在不同配置中是不同响应，不当成独立题。对象盲核意见不一致或与API不同，但无人工GT的观察不自动计为视觉失败。单样例7次HTTP403无模型回答，单列于01_status/04_cost，不并入模型能力错误池。离线回放没有新模型输出，不重复抽样。

依据已有评分文件抽取失败，没有更改旧分数。从全部已有真实结果抽样，而不是假装存在最近的完整验证集。按**任务×问题类型**分层、随机种子0、比例最大余数分配（非空层至少1条），抽100条。层内先按audit_id排序，使用Python random.Random(0).sample。完整池见03_error_population.jsonl，正式样本见03_errors.jsonl，分配与算法见03_sampling.json。

ScanQA标注没有官方问题类型字段，因此按how many/what color/where等开头词粗分，其他保留其他what/which或其他问句。paired10人工定义的color/count/spatial不伪装成官方分类。SQA3D虽有sqa_type但没有已运行样本。

## 错误标签口径

主标签互斥，用于下表比例；secondary_error_tags单列参考冲突，不加入主标签之和。counting只表示可解析数字与参考不匹配，不代表已证明漏计、重计或空间推理根因。object_recog表示类别答案与参考不符，仍可能是选错目标。other包括UNKNOWN/未决或颜色不符但原因未知。format来自已有冻结schema失败。metric_artifact包含9条已存数字格式诊断和2条未经人工确认的同义词候选，不将其直接算成新的正确率。

marker/spatial/missing_view根因缺少独立对象或关系真值时不强行标注。label_issue作为次标签只表示参考数量冲突可疑，不能确定哪条参考错误。各条均给证据说明及置信边界。

| 主标签 | 全部失败n | 全部失败占比 | 抽样n | 抽样占比 |
| --- | --- | --- | --- | --- |
| object_recog | 4 | 3.64% | 3 | 3.00% |
| spatial | 0 | 0.00% | 0 | 0.00% |
| counting | 69 | 62.73% | 62 | 62.00% |
| marker | 0 | 0.00% | 0 | 0.00% |
| missing_view | 0 | 0.00% | 0 | 0.00% |
| format | 10 | 9.09% | 10 | 10.00% |
| metric_artifact | 11 | 10.00% | 11 | 11.00% |
| label_issue | 0 | 0.00% | 0 | 0.00% |
| other | 16 | 14.55% | 14 | 14.00% |

## 按问句粗分类交叉统计（完整失败池）

| 任务/类型 | object_recog | spatial | counting | marker | missing_view | format | metric_artifact | label_issue | other | 合计 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| object_inventory/对象观察 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 3 |
| object_verify/对象观察 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 |
| qa/其他what/which | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 5 |
| qa/其他问句 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 2 |
| qa/计数 | 0 | 0 | 69 | 0 | 0 | 6 | 9 | 0 | 15 | 99 |

## 每轮失败覆盖

| 实验 | 失败单元 | 不同失败题/观察 | 说明 |
| --- | --- | --- | --- |
| paired10 | 13 | 7 | 按该轮原始主评分，含未决 |
| count_diagnostic12 | 11 | 3 | 按该轮原始主评分，含未决 |
| object_verify15 | 4 | 4 | 对象子任务只计schema失败 |
| keyframe20 | 40 | 15 | 按该轮原始主评分，含未决 |
| evidence_integration20 | 42 | 18 | 按该轮原始主评分，含未决 |

## “语义/数量匹配但被指标判错”清单（完整池，不受100条抽样限制）

| audit_id | 原回答 | 参考 | 旧分 | 核查依据 |
| --- | --- | --- | --- | --- |
| paired10:Q10_A | right | ['right side', 'to right of it'] | 0 | right与right side/to right of it的同义短答；历史助手复核，非人工确认 |
| paired10:Q10_B | right | ['right side', 'to right of it'] | 0 | right与right side/to right of it的同义短答；历史助手复核，非人工确认 |
| keyframe20:Q07_A | 2 | ['2 supports on each side', '2 sawhorse supports'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q07_B | 2 | ['2 supports on each side', '2 sawhorse supports'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q07_C | 2 | ['2 supports on each side', '2 sawhorse supports'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q08_A | 2 | ['2 boxes', 'small'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q08_B | 2 | ['2 boxes', 'small'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q08_C | 2 | ['2 boxes', 'small'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q10_A | 2 | ['2 bookshelves', '2 bookshelves'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q10_B | 2 | ['2 bookshelves', '2 bookshelves'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |
| keyframe20:Q10_C | 2 | ['2 bookshelves', '2 bookshelves'] | 0 | 既存posthoc_reference_audit确认数字匹配带名词参考，但冻结字符串EM为0 |

keyframe的Q07有each side语义，数值匹配不保证全局/每侧解释相同；Q08含不可解析参考small；它们在此仅证明评分格式敏感。没有静默重评分、删除失败或替换原主指标。count_diagnostic的六条Frame前缀问题是格式诊断，补充解析后仍无法给完整总数，因此不冒称答对被判错。

## 最近一次完整小实验

evidence_integration20的60条回答已全部终态，但只是20题子集。42条主指标失败中，数字不匹配33条（78.57%），UNKNOWN9条（21.43%）。不是42道不同题。D/C均将A原本正确的4/7题改错。D字段18/20合法，Q12/Q14字段及声明检查通过仍错改答案，不能以字段合法替代视觉正确。

参考冲突次标签共21条失败响应，覆盖8个实验内题目。旧keyframe20有5/20题参考数量冲突，新evidence有6/20题冲突；没有裁决正确真值。

## 链路失败记录

7次HTTP403另完整保存在03_transport_failures.jsonl。它们没有模型输出，error_type=other，failure_scope=transport，不加入106条问答能力失败或110条抽样池。这样既保留所有失败请求，也避免把账号访问问题计为视觉能力错误。

## missing_view核查与不足

见03_visibility_review.md，逐场景列出实际检查过的拼图/BEV与可见候选。23场景输入均已检查，但完整逐对象人工真值和对象—marker对应链仍缺失。missing_view、marker、spatial作为因果根因的真实占比均**未知**。对象级人工复核只有1份未完成草稿，不将助手盲核与模型解释写成人工结论。
