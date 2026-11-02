# 计数v2口径核验

计数v2原模块只接受纯非负阿拉伯数字输出；英文数字词或带物体名的短语属于invalid_output。本轮A/P短答案prompt允许英文词，因此v2同时反映数字格式约束；不把原输出先转数字再评分。严格EM另有统一数字/英文数字词规范化，两者应分开解读。参考的冲突/无显式数量保留，不经人工选择有利答案。

- {"config": "A", "n": 7, "correct": 2, "reference_strata": {"consistent": 5, "conflicting": 2}, "partial_reference_parse": 0, "answer_formats": {"ok": 7}, "strict_em_correct_but_v2_invalid": 0}
- {"config": "P", "n": 6, "correct": 3, "reference_strata": {"consistent": 5, "conflicting": 1}, "partial_reference_parse": 0, "answer_formats": {"ok": 6}, "strict_em_correct_but_v2_invalid": 0}
