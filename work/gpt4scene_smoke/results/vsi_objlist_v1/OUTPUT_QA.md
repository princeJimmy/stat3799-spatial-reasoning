# 输出解析与截断记录

在全部正式格结束、原定评分和完整测试完成后，核对 `paired_scores.json` 中的新条件 `parse_valid` 字段，以及对应响应的 `finish_reason`。这是输出质量记录，未修改答案、评分、剔除规则或推断检验，也未追加模型请求。

每个条件均为570题，HTTP请求最终全部成功。无法解析的答案仍按原官方实现评分，未作为链路失败剔除。

| 模型 | 条件 | 无法解析 | 其中 finish_reason=length | 其中 finish_reason=stop |
|---|---|---:|---:|---:|
| qwen3-vl-plus | R+L | 0 | 0 | 0 |
| qwen3-vl-plus | M+L | 0 | 0 | 0 |
| qwen3-vl-plus | T+L | 19 | 6 | 13 |
| qwen3.6-plus-2026-04-02 | R+L | 1 | 0 | 1 |
| qwen3.6-plus-2026-04-02 | M+L | 80 | 71 | 9 |
| qwen3.6-plus-2026-04-02 | T+L | 235 | 234 | 1 |

本表的length计数仅限无法解析的输出，不是所有响应的length总数。返回200不保证答案可解析。生成设置仍为预注册的max_tokens=256；部分响应在较长解释后触及输出上限。解读清单效应时需同时考虑这一输出完整性限制。

统计方法：按模型和条件筛选 `paired_scores.json` 中 `parse_valid == false` 的行；以该行的qid、scene_id及条件定位对应响应，分类计数 `finish_reason`。未重新读取参考答案或重新评分。
