# 指标口径核验

本轮保留上游官方函数原样，未为本轮结果修改计分规则。

上游`evaluate/utils/eval.py::calc_scanqa_score`先清理预测答案，再用原始`ref_captions`进行匹配。`utils/helper.py::clean_answer`会把阿拉伯数字转成英文数字词；原函数中参考答案的清理结果随后被原始参考覆盖。因此，参考为纯数字时，预测的同一数字可能在官方EM@1和refined EM中判0，而在沿用`run.score_answer`的对称规范化严格EM中判1。本轮计数题存在这种实际情况，实例保存于`official_count_metric_examples.json`。这属于评分口径现象，不能据此认定模型的数量判断均错误。

Markdown表将语言指标统一乘100、保留两位小数，极小的BLEU-4会显示为0.00。`test_metrics.csv`、`test_paired_metric_deltas.csv`和JSON保存原始小数精度；CIDEr的原始尺度与百分比不同。

总体区间按题有放回抽样1000次、种子0；基线和最终方案使用同一题序与重抽索引。区间不是场景聚类区间。测试只运行最终冻结方案，开发选择与可选调整规则见`dev_log.md`；本轮额外调整轮数为0。

已知费用为实际usage对应的未缓存公开标价估算，未读取账户账单；25次链路失败尝试没有usage，相关真实计费未知。所有1900个计划单元最终均取得有效响应，失败尝试单独保留，不计入准确率分母。
