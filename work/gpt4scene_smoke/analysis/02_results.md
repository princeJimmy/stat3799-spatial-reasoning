# 结果汇总

`02_results.csv` 为长表：任务×数据集×split×实验×配置×指标；`02_recorded_metrics.json`保留原报告所有聚合字段。每个固定样本/配置只见一次模型运行，因此run_count=1、均值等于观测值，运行间标准差写**未知**，不把同场景问题、不同提示或不同新题批次当作重复运行。

## 已运行主要指标

| 实验 | 任务 | 配置 | 指标 | 正确或通过/样本 | 比例 | 来源 |
| --- | --- | --- | --- | --- | --- | --- |
| paired10 | qa | A | strict_normalized_em_v1 | 4/10 | 40.00% | results/paired10/comparison.json |
| paired10 | qa | B | strict_normalized_em_v1 | 3/10 | 30.00% | results/paired10/comparison.json |
| count_diagnostic12 | qa | C1 | resolved_count_accuracy | 0/3 | 0.00% | results/count_diagnostic12/comparison.json |
| count_diagnostic12 | qa | C2 | resolved_count_accuracy | 0/3 | 0.00% | results/count_diagnostic12/comparison.json |
| count_diagnostic12 | qa | C3 | resolved_count_accuracy | 1/3 | 33.33% | results/count_diagnostic12/comparison.json |
| count_diagnostic12 | qa | C4 | resolved_count_accuracy | 0/3 | 0.00% | results/count_diagnostic12/comparison.json |
| object_verify15 | object_verify | verify | schema_valid_rate | 11/12 | 91.67% | results/object_verify15/analysis.json |
| object_verify15 | object_inventory | inventory | schema_valid_rate | 0/3 | 0.00% | results/object_verify15/analysis.json |
| keyframe20 | qa | A | strict_normalized_em_v1 | 7/20 | 35.00% | results/keyframe20/comparison.json |
| keyframe20 | qa | B | strict_normalized_em_v1 | 7/20 | 35.00% | results/keyframe20/comparison.json |
| keyframe20 | qa | C | strict_normalized_em_v1 | 6/20 | 30.00% | results/keyframe20/comparison.json |
| evidence_integration20 | qa | A | count_match_v2 | 7/20 | 35.00% | results/evidence_integration20/comparison.json |
| evidence_integration20 | qa | C | count_match_v2 | 4/20 | 20.00% | results/evidence_integration20/comparison.json |
| evidence_integration20 | qa | D | count_match_v2 | 7/20 | 35.00% | results/evidence_integration20/comparison.json |
| scanqa_scene0011_00_q0 | qa | frames_bev_success | normalized_em | 1/1 | 100.00% | results/scanqa_scene0011_00_q0/predictions.jsonl |

问答EM与对象级schema通过率不是同一种能力指标。对象核验15次HTTP成功，核验11/12、扫描0/3通过schema。暂定参照清楚椅子保留3/4，历史错帧排除1/2，参照未决保持4/5；参照来自助手而非人工GT，不能报告成总体视觉准确率。

## 事后指标与格式问题

| 记录 | A | B | C | 性质 |
| --- | --- | --- | --- | --- |
| keyframe20冻结严格EM | 7/20 | 7/20 | 6/20 | 运行前已有主指标 |
| keyframe20事后参考数字匹配 | 10/20 | 10/20 | 9/20 | 9个回答的格式敏感性诊断，不改主分 |

paired10中两个right回答的EM为0，历史助手判断与right side/to right of it同义，但未经人工确认。count_diagnostic六条Frame前缀输出的事后兼容解析率均3/3，最终resolved数仍0。不能把格式可解析写成问答答对。

## evidence_integration20预定参考分层

| 参考分层 | 样本数 | A | C | D |
| --- | --- | --- | --- | --- |
| all20 | 20 | 7/20 | 4/20 | 7/20 |
| consistent | 14 | 6/14 | 4/14 | 5/14 |
| conflicting | 6 | 1/6 | 0/6 | 2/6 |
| unscorable | 0 | 0/0 | 0/0 | 0/0 |

consistent仅指已解析数量无冲突；Q09/Q16仍有partial_parse。6题参考冲突不是6题标签已经判错。D字段18/20合规、2/20不合规，4条输出命中声明检查，皆不改变有效最终答案的评分。D和C都破坏了共享A原本正确的4/7题。

## 未计算指标与论文参考值

ScanQA的BLEU-4、METEOR、ROUGE-L、CIDEr没有本项目分数；SQA3D、ScanRefer、Multi3DRefer、Scan2Cap无本项目推理结果，相关数值均**未知**，不是0分。Multi3DRefer上游计算F1，不误写成Acc。

本地上游README没有可逐值核对的论文性能数表，仅列模型/数据链接及使用方法；现有结果JSON也没有标作论文参考的数值。因此论文参考分数标**未知**，不引用聊天中的记忆值或另行联网补值。上游具备评分函数不代表当前项目运行过这些指标。

## 逐指标完整表

| 实验 | 配置 | 题型/层 | 指标 | 值 | n | 证据类型 |
| --- | --- | --- | --- | --- | --- | --- |
| paired10 | A | 全部 | strict_normalized_em_v1 | 0.4 | 10 | 实际API实验 |
| paired10 | A | 其他what/which | strict_normalized_em_v1 | 0.5 | 4 | 实际API实验 |
| paired10 | A | 其他问句 | strict_normalized_em_v1 | 0.0 | 1 | 实际API实验 |
| paired10 | A | 计数 | strict_normalized_em_v1 | 0.0 | 3 | 实际API实验 |
| paired10 | A | 颜色 | strict_normalized_em_v1 | 1.0 | 2 | 实际API实验 |
| paired10 | B | 全部 | strict_normalized_em_v1 | 0.3 | 10 | 实际API实验 |
| paired10 | B | 其他what/which | strict_normalized_em_v1 | 0.25 | 4 | 实际API实验 |
| paired10 | B | 其他问句 | strict_normalized_em_v1 | 0.0 | 1 | 实际API实验 |
| paired10 | B | 计数 | strict_normalized_em_v1 | 0.0 | 3 | 实际API实验 |
| paired10 | B | 颜色 | strict_normalized_em_v1 | 1.0 | 2 | 实际API实验 |
| count_diagnostic12 | C1 | 全部 | resolved_count_accuracy | 0.0 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | resolved_count_accuracy | 0.0 | 3 | 实际API实验 |
| count_diagnostic12 | C3 | 全部 | resolved_count_accuracy | 0.3333333333333333 | 3 | 实际API实验 |
| count_diagnostic12 | C4 | 全部 | resolved_count_accuracy | 0.0 | 3 | 实际API实验 |
| object_verify15 | verify | 全部 | schema_valid_rate | 0.9166666666666666 | 12 | 实际API实验 |
| object_verify15 | inventory | 全部 | schema_valid_rate | 0.0 | 3 | 实际API实验 |
| keyframe20 | A | 全部 | strict_normalized_em_v1 | 0.35 | 20 | 实际API实验 |
| keyframe20 | B | 全部 | strict_normalized_em_v1 | 0.35 | 20 | 实际API实验 |
| keyframe20 | C | 全部 | strict_normalized_em_v1 | 0.3 | 20 | 实际API实验 |
| evidence_integration20 | A | 全部 | count_match_v2 | 0.35 | 20 | 实际API实验 |
| evidence_integration20 | C | 全部 | count_match_v2 | 0.2 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | count_match_v2 | 0.35 | 20 | 实际API实验 |
| keyframe20 | A | 全部 | posthoc_reference_numeric_match | 0.5 | 20 | 事后诊断 |
| keyframe20 | B | 全部 | posthoc_reference_numeric_match | 0.5 | 20 | 事后诊断 |
| keyframe20 | C | 全部 | posthoc_reference_numeric_match | 0.45 | 20 | 事后诊断 |
| count_diagnostic12 | C1 | 全部 | api_ok | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C1 | 全部 | resolved | 0 | 3 | 实际API实验 |
| count_diagnostic12 | C1 | 全部 | unresolved_or_invalid | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C1 | 全部 | mae_resolved_only | 未知 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | api_ok | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | resolved | 0 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | unresolved_or_invalid | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | mae_resolved_only | 未知 | 3 | 实际API实验 |
| count_diagnostic12 | C3 | 全部 | api_ok | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C3 | 全部 | resolved | 1 | 3 | 实际API实验 |
| count_diagnostic12 | C3 | 全部 | unresolved_or_invalid | 2 | 3 | 实际API实验 |
| count_diagnostic12 | C3 | 全部 | mae_resolved_only | 0.0 | 3 | 实际API实验 |
| count_diagnostic12 | C4 | 全部 | api_ok | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C4 | 全部 | resolved | 0 | 3 | 实际API实验 |
| count_diagnostic12 | C4 | 全部 | unresolved_or_invalid | 3 | 3 | 实际API实验 |
| count_diagnostic12 | C4 | 全部 | mae_resolved_only | 未知 | 3 | 实际API实验 |
| count_diagnostic12 | C2 | 全部 | supplemental_frame_label_parse_rate | 1.0 | 3 | 事后诊断 |
| count_diagnostic12 | C4 | 全部 | supplemental_frame_label_parse_rate | 1.0 | 3 | 事后诊断 |
| object_verify15 | verify | 全部 | consensus_chairs_retained | 0.75 | 4 | 实际API实验 |
| object_verify15 | verify | 全部 | historic_consensus_errors_rejected | 0.5 | 2 | 实际API实验 |
| object_verify15 | verify | 全部 | unresolved_reference_preserved | 0.8 | 5 | 实际API实验 |
| object_verify15 | verify | 全部 | decision_retained | 4 | 12 | 实际API实验 |
| object_verify15 | verify | 全部 | decision_unresolved | 6 | 12 | 实际API实验 |
| object_verify15 | verify | 全部 | decision_invalid_or_failed | 1 | 12 | 实际API实验 |
| object_verify15 | verify | 全部 | decision_rejected | 1 | 12 | 实际API实验 |
| keyframe20 | A | 全部 | unknown | 1 | 20 | 实际API实验 |
| keyframe20 | A | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| keyframe20 | A | 全部 | request_failed | 0 | 20 | 实际API实验 |
| keyframe20 | B | 全部 | unknown | 0 | 20 | 实际API实验 |
| keyframe20 | B | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| keyframe20 | B | 全部 | request_failed | 0 | 20 | 实际API实验 |
| keyframe20 | C | 全部 | unknown | 0 | 20 | 实际API实验 |
| keyframe20 | C | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| keyframe20 | C | 全部 | request_failed | 0 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_corrected | 0 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_regressed | 0 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_both_correct | 7 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_both_wrong | 13 | 20 | 实际API实验 |
| keyframe20 | B_vs_A | 全部 | paired_net_correct_change | 0 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_corrected | 1 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_regressed | 2 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_both_correct | 5 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_both_wrong | 12 | 20 | 实际API实验 |
| keyframe20 | C_vs_A | 全部 | paired_net_correct_change | -1 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_corrected | 1 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_regressed | 2 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_both_correct | 5 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_both_wrong | 12 | 20 | 实际API实验 |
| keyframe20 | C_vs_B | 全部 | paired_net_correct_change | -1 | 20 | 实际API实验 |
| evidence_integration20 | A | 全部 | unknown | 4 | 20 | 实际API实验 |
| evidence_integration20 | A | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| evidence_integration20 | A | 全部 | request_failed | 0 | 20 | 实际API实验 |
| evidence_integration20 | C | 全部 | unknown | 4 | 20 | 实际API实验 |
| evidence_integration20 | C | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| evidence_integration20 | C | 全部 | request_failed | 0 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | unknown | 1 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | invalid_output | 0 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | request_failed | 0 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_corrected | 1 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_regressed | 4 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_both_correct | 3 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_both_wrong | 12 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_net_correct_change | -3 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_initial_correct_denominator | 7 | 20 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_harmful_revision_rate | 0.5714285714285714 | 7 | 实际API实验 |
| evidence_integration20 | C_vs_A | 全部 | paired_answers_changed | 7 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_corrected | 4 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_regressed | 4 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_both_correct | 3 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_both_wrong | 9 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_net_correct_change | 0 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_initial_correct_denominator | 7 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_harmful_revision_rate | 0.5714285714285714 | 7 | 实际API实验 |
| evidence_integration20 | D_vs_A | 全部 | paired_answers_changed | 11 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_denominator | 20 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_corrected | 4 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_regressed | 1 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_both_correct | 3 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_both_wrong | 12 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_net_correct_change | 3 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_initial_correct_denominator | 4 | 20 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_harmful_revision_rate | 0.25 | 4 | 实际API实验 |
| evidence_integration20 | D_vs_C | 全部 | paired_answers_changed | 6 | 20 | 实际API实验 |
| evidence_integration20 | A/all20 | 全部 | reference_stratum_accuracy | 0.35 | 20 | 实际API实验 |
| evidence_integration20 | C/all20 | 全部 | reference_stratum_accuracy | 0.2 | 20 | 实际API实验 |
| evidence_integration20 | D/all20 | 全部 | reference_stratum_accuracy | 0.35 | 20 | 实际API实验 |
| evidence_integration20 | A/consistent | 全部 | reference_stratum_accuracy | 0.42857142857142855 | 14 | 实际API实验 |
| evidence_integration20 | C/consistent | 全部 | reference_stratum_accuracy | 0.2857142857142857 | 14 | 实际API实验 |
| evidence_integration20 | D/consistent | 全部 | reference_stratum_accuracy | 0.35714285714285715 | 14 | 实际API实验 |
| evidence_integration20 | A/conflicting | 全部 | reference_stratum_accuracy | 0.16666666666666666 | 6 | 实际API实验 |
| evidence_integration20 | C/conflicting | 全部 | reference_stratum_accuracy | 0.0 | 6 | 实际API实验 |
| evidence_integration20 | D/conflicting | 全部 | reference_stratum_accuracy | 0.3333333333333333 | 6 | 实际API实验 |
| evidence_integration20 | A/unscorable | 全部 | reference_stratum_accuracy | 未知 | 0 | 实际API实验 |
| evidence_integration20 | C/unscorable | 全部 | reference_stratum_accuracy | 未知 | 0 | 实际API实验 |
| evidence_integration20 | D/unscorable | 全部 | reference_stratum_accuracy | 未知 | 0 | 实际API实验 |
| evidence_integration20 | D | 全部 | declaration_usable_D_outputs | 20 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | declaration_metadata_valid | 18 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | declaration_metadata_invalid | 2 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | declaration_declared_policy_violations | 4 | 20 | 实际API实验 |
| evidence_integration20 | D | 全部 | declaration_decreases | 5 | 20 | 实际API实验 |
| modification_acceptance | keep_A/all20 | 全部 | offline_replay_accuracy | 0.35 | 20 | 离线回放 |
| modification_acceptance | keep_A/consistent | 全部 | offline_replay_accuracy | 0.42857142857142855 | 14 | 离线回放 |
| modification_acceptance | keep_A/conflicting | 全部 | offline_replay_accuracy | 0.16666666666666666 | 6 | 离线回放 |
| modification_acceptance | keep_A/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | take_D/all20 | 全部 | offline_replay_accuracy | 0.35 | 20 | 离线回放 |
| modification_acceptance | take_D/consistent | 全部 | offline_replay_accuracy | 0.35714285714285715 | 14 | 离线回放 |
| modification_acceptance | take_D/conflicting | 全部 | offline_replay_accuracy | 0.3333333333333333 | 6 | 离线回放 |
| modification_acceptance | take_D/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | metadata/all20 | 全部 | offline_replay_accuracy | 0.35 | 20 | 离线回放 |
| modification_acceptance | metadata/consistent | 全部 | offline_replay_accuracy | 0.35714285714285715 | 14 | 离线回放 |
| modification_acceptance | metadata/conflicting | 全部 | offline_replay_accuracy | 0.3333333333333333 | 6 | 离线回放 |
| modification_acceptance | metadata/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | policy/all20 | 全部 | offline_replay_accuracy | 0.45 | 20 | 离线回放 |
| modification_acceptance | policy/consistent | 全部 | offline_replay_accuracy | 0.5 | 14 | 离线回放 |
| modification_acceptance | policy/conflicting | 全部 | offline_replay_accuracy | 0.3333333333333333 | 6 | 离线回放 |
| modification_acceptance | policy/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | metadata_policy/all20 | 全部 | offline_replay_accuracy | 0.4 | 20 | 离线回放 |
| modification_acceptance | metadata_policy/consistent | 全部 | offline_replay_accuracy | 0.42857142857142855 | 14 | 离线回放 |
| modification_acceptance | metadata_policy/conflicting | 全部 | offline_replay_accuracy | 0.3333333333333333 | 6 | 离线回放 |
| modification_acceptance | metadata_policy/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | agree_CD/all20 | 全部 | offline_replay_accuracy | 0.25 | 20 | 离线回放 |
| modification_acceptance | agree_CD/consistent | 全部 | offline_replay_accuracy | 0.35714285714285715 | 14 | 离线回放 |
| modification_acceptance | agree_CD/conflicting | 全部 | offline_replay_accuracy | 0.0 | 6 | 离线回放 |
| modification_acceptance | agree_CD/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | increase_new_visible/all20 | 全部 | offline_replay_accuracy | 0.45 | 20 | 离线回放 |
| modification_acceptance | increase_new_visible/consistent | 全部 | offline_replay_accuracy | 0.5714285714285714 | 14 | 离线回放 |
| modification_acceptance | increase_new_visible/conflicting | 全部 | offline_replay_accuracy | 0.16666666666666666 | 6 | 离线回放 |
| modification_acceptance | increase_new_visible/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| modification_acceptance | no_decrease_control/all20 | 全部 | offline_replay_accuracy | 0.55 | 20 | 离线回放 |
| modification_acceptance | no_decrease_control/consistent | 全部 | offline_replay_accuracy | 0.5714285714285714 | 14 | 离线回放 |
| modification_acceptance | no_decrease_control/conflicting | 全部 | offline_replay_accuracy | 0.5 | 6 | 离线回放 |
| modification_acceptance | no_decrease_control/unscorable | 全部 | offline_replay_accuracy | 未知 | 0 | 离线回放 |
| scanqa_scene0011_00_q0 | frames_bev_success | 全部 | normalized_em | 1 | 1 | 实际API实验 |
| 未运行 | 上游实现 | 全部 | EM | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | EM_refined | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | BLEU-4 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | METEOR | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | ROUGE-L | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | CIDEr | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | Acc@0.25 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | Acc@0.5 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | F1@0.25 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | F1@0.5 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | BLEU-4@0.25 | 未知 | 未知 | 未运行 |
| 未运行 | 上游实现 | 全部 | CIDEr@0.5 | 未知 | 未知 | 未运行 |
| 未运行 | 本地API流程 | 全部 | BLEU-4 | 未知 | 未知 | 未运行 |
| 未运行 | 本地API流程 | 全部 | METEOR | 未知 | 未知 | 未运行 |
| 未运行 | 本地API流程 | 全部 | ROUGE-L | 未知 | 未知 | 未运行 |
| 未运行 | 本地API流程 | 全部 | CIDEr | 未知 | 未知 | 未运行 |
