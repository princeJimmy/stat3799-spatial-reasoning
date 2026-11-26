# 实验代码地图

这个目录下平铺着 273 个 Python 文件，其中 106 个是测试。大多数文件名以实验名开头，对应[实验总索引](results/README.md)里的同名目录。这些脚本按模块名互相导入，用 `Path(__file__)` 定位数据和结果，冻结清单里也记着它们的路径和哈希，所以文件位置不能再动。

**重跑脚本要小心。** 很多脚本的默认输出目录就是它们自己的档案目录。2026-11-25 静态核查时，有 **137 个入口**在某种运行方式下会默认写进当时 33 个实验档案目录中的一个，其中 1 个写的是测试日志。例如，`run.py prepare` 不带 `--output` 会写进 `results/scanqa_scene0011_00_q0/`，`modification_acceptance.py` 不带 `--out` 会写进 `results/modification_acceptance/`。只是查看结果的话，读现有记录就够了。能指定输出目录的脚本，回放时一定要指定一个新目录；输出目录写死的脚本，不要在这个工作树里重跑。万一误写了档案文件，先在仓库根目录运行 `git status --short` 找到被改动的文件，确认要丢弃的只是这次误写，再用 `git restore -- <文件路径>` 恢复。

想看最终方法，可以按这个顺序读：[题型路由和回退规则](routed_confirm_v1.py)、[工具算距离和合并实例](metric_tool_check_v2.py)、[融合与候选选择](offline_fusion_v1.py)，最后是[两批留出题的评估](routed_confirm_v1_analysis.py)。方法和指标的定义见[实验代号与读表约定](../../docs/experiment_conventions.md)。

## 按实验分组

第一列链接到这个实验的档案目录。文件名后缀大致说明了用途：`inputs` / `assets` 准备输入，`runtime` / `experiment` 发送请求，`workflow` 把各个步骤串起来，`analysis` / `scoring` 做分析和评分。为了省地方，以 `…` 开头的链接名省略了本行的实验名，测试一栏还省略了 `test_`。

| 实验与结果 | 脚本 | 测试 |
| --- | --- | --- |
| [scanqa_scene0011_00_q0](results/scanqa_scene0011_00_q0/)<br>单题冒烟 | [fetch_sample.py](fetch_sample.py) · [run.py](run.py) | [test_smoke.py](test_smoke.py) |
| [paired10](results/paired10/)<br>拼图与 BEV | [paired_experiment.py](paired_experiment.py) | [test_paired_experiment.py](test_paired_experiment.py) |
| [count_diagnostic12](results/count_diagnostic12/)<br>计数诊断 | [count_diagnostic.py](count_diagnostic.py) | [test_count_diagnostic.py](test_count_diagnostic.py) |
| [object_verify15](results/object_verify15/)<br>逐个核验物体 | [analyze_object_verify.py](analyze_object_verify.py) · [object_verify.py](object_verify.py) | [test_object_analysis.py](test_object_analysis.py) · [test_object_verify.py](test_object_verify.py) |
| [protocol_revision_v2](results/protocol_revision_v2/)<br>核验协议与人工复核 | [build_human_review_packet.py](build_human_review_packet.py) · [object_protocol_v2.py](object_protocol_v2.py) | [test_human_review_packet.py](test_human_review_packet.py) · [test_object_protocol_v2.py](test_object_protocol_v2.py) |
| [keyframe20](results/keyframe20/)<br>关键帧复核 | [keyframe_analysis.py](keyframe_analysis.py) · [keyframe_assets.py](keyframe_assets.py) · [keyframe_experiment.py](keyframe_experiment.py)<br>[keyframe_reference_audit.py](keyframe_reference_audit.py) | [test_keyframe_analysis.py](test_keyframe_analysis.py) · [test_keyframe_assets.py](test_keyframe_assets.py) · [test_keyframe_experiment.py](test_keyframe_experiment.py)<br>[test_keyframe_reference_audit.py](test_keyframe_reference_audit.py) |
| [evidence_integration20](results/evidence_integration20/)<br>全局证据整合 | [evidence_integration_analysis.py](evidence_integration_analysis.py) · [evidence_integration_assets.py](evidence_integration_assets.py) · [evidence_integration_experiment.py](evidence_integration_experiment.py)<br>[integration_protocol.py](integration_protocol.py) | [test_evidence_integration_assets.py](test_evidence_integration_assets.py) · [test_evidence_integration_experiment.py](test_evidence_integration_experiment.py) · [test_integration_protocol.py](test_integration_protocol.py) |
| [modification_acceptance](results/modification_acceptance/)<br>修改接受规则 | [modification_acceptance.py](modification_acceptance.py) · […_details.py](modification_acceptance_details.py) | [test_modification_acceptance.py](test_modification_acceptance.py) |
| [fresh_validation40](results/fresh_validation40/)<br>新场景计数验证 | [fresh_validation_analysis.py](fresh_validation_analysis.py) · [fresh_validation_assets.py](fresh_validation_assets.py) · [fresh_validation_experiment.py](fresh_validation_experiment.py)<br>[ledger_protocol.py](ledger_protocol.py) | [test_fresh_validation.py](test_fresh_validation.py) · [test_ledger_protocol.py](test_ledger_protocol.py) |
| [spatial40](results/spatial40/)<br>非计数空间关系 | [spatial_analysis.py](spatial_analysis.py) · [spatial_assets.py](spatial_assets.py) · [spatial_experiment.py](spatial_experiment.py)<br>[spatial_scoring.py](spatial_scoring.py) | [test_spatial.py](test_spatial.py) |
| [baseline_v1](results/baseline_v1/)<br>ScanQA 基线 | [baseline_v1.py](baseline_v1.py) · […_finalize.py](baseline_v1_finalize.py) · […_partial.py](baseline_v1_partial.py)<br>[…_recovery_probe.py](baseline_v1_recovery_probe.py) · […_resume_complete.py](baseline_v1_resume_complete.py) · […_score.py](baseline_v1_score.py) | — |
| [improve_v1](results/improve_v1/)<br>提示与答案后处理 | […_analysis.py](improve_v1_analysis.py) · […_driver.py](improve_v1_driver.py) · […_experiment.py](improve_v1_experiment.py)<br>[…_prepare.py](improve_v1_prepare.py) · […_reporting.py](improve_v1_reporting.py) · […_rules.py](improve_v1_rules.py) | […_rules.py](test_improve_v1_rules.py) |
| [analysis_v2](results/analysis_v2/)<br>参考一致性与消融 | […_analysis.py](analysis_v2_analysis.py) · […_experiment.py](analysis_v2_experiment.py) · […_resume_budget40.py](analysis_v2_resume_budget40.py)<br>[…_resume_budget60.py](analysis_v2_resume_budget60.py) · [reference_ceiling.py](reference_ceiling.py) | […_analysis.py](test_analysis_v2_analysis.py) · […_experiment.py](test_analysis_v2_experiment.py) · […_resume_budget40.py](test_analysis_v2_resume_budget40.py)<br>[…_resume_budget60.py](test_analysis_v2_resume_budget60.py) |
| [objlist_v1](results/objlist_v1/)<br>物体清单 | [objlist_v1.py](objlist_v1.py) · […_analysis.py](objlist_v1_analysis.py) · […_error_analysis.py](objlist_v1_error_analysis.py)<br>[…_experiment.py](objlist_v1_experiment.py) · […_finalize.py](objlist_v1_finalize.py) · […_fresh.py](objlist_v1_fresh.py)<br>[…_parallel.py](objlist_v1_parallel.py) · […_recover_interruption.py](objlist_v1_recover_interruption.py) | [test_objlist_v1.py](test_objlist_v1.py) · […_analysis.py](test_objlist_v1_analysis.py) · […_experiment.py](test_objlist_v1_experiment.py)<br>[…_finalize.py](test_objlist_v1_finalize.py) · […_fresh.py](test_objlist_v1_fresh.py) · […_recover_interruption.py](test_objlist_v1_recover_interruption.py) |
| [factors_v1](results/factors_v1/)<br>编号、BEV 与帧数 | [factors_v1.py](factors_v1.py) · […_analysis.py](factors_v1_analysis.py) · […_experiment.py](factors_v1_experiment.py)<br>[…_prepare.py](factors_v1_prepare.py) · [marker_removal.py](marker_removal.py) | [test_factors_v1.py](test_factors_v1.py) · […_analysis.py](test_factors_v1_analysis.py) · […_experiment.py](test_factors_v1_experiment.py) |
| [gpt4o_v1](results/gpt4o_v1/)<br>GPT-4o 的编号复测 | […_analysis.py](gpt4o_v1_analysis.py) · […_inputs.py](gpt4o_v1_inputs.py) · […_runner.py](gpt4o_v1_runner.py)<br>[…_workflow.py](gpt4o_v1_workflow.py) | […_analysis.py](test_gpt4o_v1_analysis.py) · […_inputs.py](test_gpt4o_v1_inputs.py) · […_runner.py](test_gpt4o_v1_runner.py) |
| [sparse_v1](results/sparse_v1/)<br>稀疏编号 | […_analysis.py](sparse_v1_analysis.py) · […_dev_render.py](sparse_v1_dev_render.py) · […_inputs.py](sparse_v1_inputs.py)<br>[…_ocr.py](sparse_v1_ocr.py) · […_predictions.py](sparse_v1_predictions.py) · […_prepare.py](sparse_v1_prepare.py)<br>[…_render.py](sparse_v1_render.py) · […_runtime.py](sparse_v1_runtime.py) · […_workflow.py](sparse_v1_workflow.py) | […_analysis.py](test_sparse_v1_analysis.py) · […_inputs.py](test_sparse_v1_inputs.py) · […_ocr.py](test_sparse_v1_ocr.py)<br>[…_predictions.py](test_sparse_v1_predictions.py) · […_render.py](test_sparse_v1_render.py) · […_runtime.py](test_sparse_v1_runtime.py) |
| [vsi_v1](results/vsi_v1/)<br>ScanNet 去偏集组件分析 | […_analysis.py](vsi_v1_analysis.py) · […_feasibility.py](vsi_v1_feasibility.py) · […_inputs.py](vsi_v1_inputs.py)<br>[…_recovery.py](vsi_v1_recovery.py) · […_runtime.py](vsi_v1_runtime.py) · […_scoring.py](vsi_v1_scoring.py)<br>[…_workflow.py](vsi_v1_workflow.py) | […_analysis.py](test_vsi_v1_analysis.py) · […_feasibility.py](test_vsi_v1_feasibility.py) · […_inputs.py](test_vsi_v1_inputs.py)<br>[…_recovery.py](test_vsi_v1_recovery.py) · […_runtime.py](test_vsi_v1_runtime.py) · […_scoring.py](test_vsi_v1_scoring.py)<br>[…_workflow.py](test_vsi_v1_workflow.py) |
| [vsi_v2](results/vsi_v2/)<br>原视频帧对照 | […_analysis.py](vsi_v2_analysis.py) · […_download.py](vsi_v2_download.py) · […_frames.py](vsi_v2_frames.py)<br>[…_inputs.py](vsi_v2_inputs.py) · […_prepare.py](vsi_v2_prepare.py) · […_resume.py](vsi_v2_resume.py)<br>[…_runtime.py](vsi_v2_runtime.py) · […_workflow.py](vsi_v2_workflow.py) | […_analysis.py](test_vsi_v2_analysis.py) · […_offline.py](test_vsi_v2_offline.py) · […_resume.py](test_vsi_v2_resume.py)<br>[…_runtime.py](test_vsi_v2_runtime.py) · […_workflow.py](test_vsi_v2_workflow.py) |
| [vsi_v3](results/vsi_v3/)<br>换用第二个千问模型 | […_analysis.py](vsi_v3_analysis.py) · […_inputs.py](vsi_v3_inputs.py) · […_model_check.py](vsi_v3_model_check.py)<br>[…_resume36.py](vsi_v3_resume36.py) · […_runtime.py](vsi_v3_runtime.py) · […_select_available.py](vsi_v3_select_available.py)<br>[…_select_model.py](vsi_v3_select_model.py) · […_workflow.py](vsi_v3_workflow.py) | […_experiment.py](test_vsi_v3_experiment.py) · […_model_check.py](test_vsi_v3_model_check.py) · […_resume36.py](test_vsi_v3_resume36.py)<br>[…_select_available.py](test_vsi_v3_select_available.py) · […_select_model.py](test_vsi_v3_select_model.py) |
| [vsi_objlist_v1](results/vsi_objlist_v1/)<br>双模型物体清单 | […_amended.py](vsi_objlist_v1_amended.py) · […_amended_analysis.py](vsi_objlist_v1_amended_analysis.py) · […_analysis.py](vsi_objlist_v1_analysis.py)<br>[…_inputs.py](vsi_objlist_v1_inputs.py) · […_runtime.py](vsi_objlist_v1_runtime.py) · […_workflow.py](vsi_objlist_v1_workflow.py) | [test_vsi_objlist_v1.py](test_vsi_objlist_v1.py) · […_amended.py](test_vsi_objlist_v1_amended.py) |
| [metric_tool_check_v1](results/metric_tool_check_v1/)<br>检查度量工具 | [metric_tool_check_v1.py](metric_tool_check_v1.py) | [test_metric_tool_check_v1.py](test_metric_tool_check_v1.py) |
| [metric_tool_check_v2](results/metric_tool_check_v2/)<br>类别对齐和合并 | [metric_tool_check_v2.py](metric_tool_check_v2.py) | [test_metric_tool_check_v2.py](test_metric_tool_check_v2.py) |
| [vsi_metric_confirm_v1](results/vsi_metric_confirm_v1/)<br>首批留出度量确证 | […_analysis.py](vsi_metric_confirm_v1_analysis.py) · […_inputs.py](vsi_metric_confirm_v1_inputs.py) · […_runtime.py](vsi_metric_confirm_v1_runtime.py)<br>[…_workflow.py](vsi_metric_confirm_v1_workflow.py) | [test_vsi_metric_confirm_v1.py](test_vsi_metric_confirm_v1.py) |
| [vsi_metric_confirm_v2](results/vsi_metric_confirm_v2/)<br>新场景度量确证 | […_analysis.py](vsi_metric_confirm_v2_analysis.py) · […_inputs.py](vsi_metric_confirm_v2_inputs.py) · […_runtime.py](vsi_metric_confirm_v2_runtime.py)<br>[…_workflow.py](vsi_metric_confirm_v2_workflow.py) | [test_vsi_metric_confirm_v2.py](test_vsi_metric_confirm_v2.py) |
| [offline_fusion_v1](results/offline_fusion_v1/)<br>离线融合与选实例 | [offline_fusion_v1.py](offline_fusion_v1.py) | [test_offline_fusion_v1.py](test_offline_fusion_v1.py) |
| [vsi_reason_pilot_v1](results/vsi_reason_pilot_v1/)<br>思考、清单及均匀帧 | […_amended.py](vsi_reason_pilot_v1_amended.py) · […_amended_analysis.py](vsi_reason_pilot_v1_amended_analysis.py) · […_analysis.py](vsi_reason_pilot_v1_analysis.py)<br>[…_budget50.py](vsi_reason_pilot_v1_budget50.py) · […_inputs.py](vsi_reason_pilot_v1_inputs.py) · […_runtime.py](vsi_reason_pilot_v1_runtime.py)<br>[…_usage.py](vsi_reason_pilot_v1_usage.py) · […_workflow.py](vsi_reason_pilot_v1_workflow.py) | [test_vsi_reason_pilot_v1.py](test_vsi_reason_pilot_v1.py) · […_amended.py](test_vsi_reason_pilot_v1_amended.py) · […_budget50.py](test_vsi_reason_pilot_v1_budget50.py)<br>[…_usage.py](test_vsi_reason_pilot_v1_usage.py) |
| [routed_confirm_v1](results/routed_confirm_v1/)<br>路由器 v1 确证 | [routed_confirm_v1.py](routed_confirm_v1.py) · […_analysis.py](routed_confirm_v1_analysis.py) · […_inputs.py](routed_confirm_v1_inputs.py)<br>[…_runtime.py](routed_confirm_v1_runtime.py) | [test_routed_confirm_v1.py](test_routed_confirm_v1.py) |
| [routed_confirm_q3_v1](results/routed_confirm_q3_v1/)<br>q3 路由器重复 | […_analysis.py](routed_confirm_q3_v1_analysis.py) · […_inputs.py](routed_confirm_q3_v1_inputs.py) · […_runtime.py](routed_confirm_q3_v1_runtime.py) | [test_routed_confirm_q3_v1.py](test_routed_confirm_q3_v1.py) |
| [router_ext_screen_v1](results/router_ext_screen_v1/)<br>扩展组件筛选 | [router_ext_screen_v1.py](router_ext_screen_v1.py) | [test_router_ext_screen_v1.py](test_router_ext_screen_v1.py) |
| [router_v2_confirm_v1](results/router_v2_confirm_v1/)<br>两个新组件的留出确证 | […_amended.py](router_v2_confirm_v1_amended.py) · […_amended_analysis.py](router_v2_confirm_v1_amended_analysis.py) · […_analysis.py](router_v2_confirm_v1_analysis.py)<br>[…_inputs.py](router_v2_confirm_v1_inputs.py) · […_runtime.py](router_v2_confirm_v1_runtime.py) | [test_router_v2_confirm_v1.py](test_router_v2_confirm_v1.py) · […_amended.py](test_router_v2_confirm_v1_amended.py) · […_amended_analysis.py](test_router_v2_confirm_v1_amended_analysis.py)<br>[…_analysis.py](test_router_v2_confirm_v1_analysis.py) |
| [routed_confirm_kimi_v1](results/routed_confirm_kimi_v1/)<br>Kimi 路由器重复 | [routed_confirm_kimi_v1.py](routed_confirm_kimi_v1.py) · […_calibration.py](routed_confirm_kimi_v1_calibration.py) · […_confirmation.py](routed_confirm_kimi_v1_confirmation.py)<br>[…_development.py](routed_confirm_kimi_v1_development.py) · […_pilot_report.py](routed_confirm_kimi_v1_pilot_report.py) · […_report.py](routed_confirm_kimi_v1_report.py)<br>[…_revised.py](routed_confirm_kimi_v1_revised.py) · […_transport.py](routed_confirm_kimi_v1_transport.py) · […_workflow.py](routed_confirm_kimi_v1_workflow.py) | [test_routed_confirm_kimi_v1.py](test_routed_confirm_kimi_v1.py) · […_confirmation.py](test_routed_confirm_kimi_v1_confirmation.py) · […_development.py](test_routed_confirm_kimi_v1_development.py)<br>[…_pilot_report.py](test_routed_confirm_kimi_v1_pilot_report.py) · […_revised.py](test_routed_confirm_kimi_v1_revised.py) · […_transport.py](test_routed_confirm_kimi_v1_transport.py)<br>[…_workflow.py](test_routed_confirm_kimi_v1_workflow.py) |
| [gpt4o_vsi_v1](results/gpt4o_vsi_v1/)<br>GPT-4o 路由器和编号 | […_direction.py](gpt4o_vsi_v1_direction.py) · […_inputs.py](gpt4o_vsi_v1_inputs.py) · […_live_guard.py](gpt4o_vsi_v1_live_guard.py)<br>[…_numeric_gate.py](gpt4o_vsi_v1_numeric_gate.py) · […_numeric_guard.py](gpt4o_vsi_v1_numeric_guard.py) · […_numeric_run.py](gpt4o_vsi_v1_numeric_run.py)<br>[…_phase2.py](gpt4o_vsi_v1_phase2.py) · […_probe.py](gpt4o_vsi_v1_probe.py) · […_rate_guard.py](gpt4o_vsi_v1_rate_guard.py)<br>[…_rate_preflight.py](gpt4o_vsi_v1_rate_preflight.py) · […_rate_run.py](gpt4o_vsi_v1_rate_run.py) · […_scoring.py](gpt4o_vsi_v1_scoring.py)<br>[…_tests.py](gpt4o_vsi_v1_tests.py) · […_transport.py](gpt4o_vsi_v1_transport.py) · […_v5_guard.py](gpt4o_vsi_v1_v5_guard.py)<br>[…_v5_preflight.py](gpt4o_vsi_v1_v5_preflight.py) · […_v5_run.py](gpt4o_vsi_v1_v5_run.py) · […_v5_supplement.py](gpt4o_vsi_v1_v5_supplement.py)<br>[…_v6_guard.py](gpt4o_vsi_v1_v6_guard.py) · […_v6_preflight.py](gpt4o_vsi_v1_v6_preflight.py) · […_v6_run.py](gpt4o_vsi_v1_v6_run.py)<br>[…_v6_transport.py](gpt4o_vsi_v1_v6_transport.py) · […_word_gate.py](gpt4o_vsi_v1_word_gate.py) · […_word_guard.py](gpt4o_vsi_v1_word_guard.py)<br>[…_word_parser.py](gpt4o_vsi_v1_word_parser.py) · […_words_run.py](gpt4o_vsi_v1_words_run.py) · […_workflow.py](gpt4o_vsi_v1_workflow.py) | […_direction.py](test_gpt4o_vsi_v1_direction.py) · […_inputs.py](test_gpt4o_vsi_v1_inputs.py) · […_live_guard.py](test_gpt4o_vsi_v1_live_guard.py)<br>[…_numeric_gate.py](test_gpt4o_vsi_v1_numeric_gate.py) · […_numeric_guard.py](test_gpt4o_vsi_v1_numeric_guard.py) · […_numeric_run.py](test_gpt4o_vsi_v1_numeric_run.py)<br>[…_rate_guard.py](test_gpt4o_vsi_v1_rate_guard.py) · […_rate_preflight.py](test_gpt4o_vsi_v1_rate_preflight.py) · […_rate_run.py](test_gpt4o_vsi_v1_rate_run.py)<br>[…_scoring.py](test_gpt4o_vsi_v1_scoring.py) · […_transport.py](test_gpt4o_vsi_v1_transport.py) · […_v5_guard.py](test_gpt4o_vsi_v1_v5_guard.py)<br>[…_v5_run.py](test_gpt4o_vsi_v1_v5_run.py) · […_v5_supplement.py](test_gpt4o_vsi_v1_v5_supplement.py) · […_v6_guard.py](test_gpt4o_vsi_v1_v6_guard.py)<br>[…_v6_run.py](test_gpt4o_vsi_v1_v6_run.py) · […_v6_transport.py](test_gpt4o_vsi_v1_v6_transport.py) · […_word_gate.py](test_gpt4o_vsi_v1_word_gate.py)<br>[…_word_guard.py](test_gpt4o_vsi_v1_word_guard.py) · […_word_parser.py](test_gpt4o_vsi_v1_word_parser.py) · […_words_run.py](test_gpt4o_vsi_v1_words_run.py)<br>[…_workflow.py](test_gpt4o_vsi_v1_workflow.py) |

### 其他程序

[count_scoring_v2.py](count_scoring_v2.py) 是几轮计数实验共用的离线评分器，负责处理英文数词、计数参考答案不一致和无效回答；[test_count_scoring_v2.py](test_count_scoring_v2.py) 检查它的解析和评分规则。单题入口 [run.py](run.py) 和样例下载器 [fetch_sample.py](fetch_sample.py) 也被后面的多个实验复用。

还有几个程序放在子目录里：

- 支持目录里有 [analysis_v2 的剩余预算收尾脚本](operations/analysis_v2_finalize_usage60.py)及其[早期版本](operations/analysis_v2_finalize_usage.py)，还有[测试隔离钩子](gpt4o_vsi_v1_test_support/sitecustomize.py)。
- [2026-11-02 的早期审计快照](analysis/)由同目录的 [audit.py](analysis/audit.py) 生成，只覆盖当时的 ScanQA 实验，内容保持原样。
- GPT-4o 的[作答格式统计](results/gpt4o_vsi_v1/posthoc_format.py)、[逐题分解](results/gpt4o_vsi_v1/posthoc_decomposition.py)和对应的[格式测试](results/gpt4o_vsi_v1/test_posthoc_format.py)、[分解测试](results/gpt4o_vsi_v1/test_posthoc_decomposition.py)，与报告放在同一个结果目录里。
- 千问与 GPT-4o 的英文数词对照：[rescore.py](results/qwen_posthoc_format/rescore.py) 按两套解析规则重算编号效应，[report.py](results/qwen_posthoc_format/report.py) 生成报告，[test_rescore.py](results/qwen_posthoc_format/test_rescore.py) 检查解析和计分。
- 面积题的事后对照：[area_posthoc.py](results/area_posthoc_hull/area_posthoc.py) 为凸包拟合系数，重算四个模型的面积题并生成报告；[test_area_posthoc.py](results/area_posthoc_hull/test_area_posthoc.py) 检查计分、系数和按场景留一。
- 面积题按 ReVSI 复核：[area_revsi.py](results/area_posthoc_revsi/area_revsi.py) 用 ReVSI 的房间边界重算面积题，也能从 ReVSI 原文件重建面积表；[test_area_revsi.py](results/area_posthoc_revsi/test_area_revsi.py) 检查面积计算、匹配规则和结果重现。
- 路由器结果的范围核对：[scope.py](results/router_scope_posthoc/scope.py) 统计两批留出题与开发集的重叠、全部题的涨幅和清单规则改动的影响；[test_scope.py](results/router_scope_posthoc/test_scope.py) 检查这些数能否重现。
- 距离题的常数估计对照：[distance_constant.py](results/distance_posthoc_constant/distance_constant.py) 用开发集中位数代替模型估计，重算多候选距离题；[test_distance_constant.py](results/distance_posthoc_constant/test_distance_constant.py) 检查常数、选候选规则和结果重现。
- 随各自实验归档的还有：[人工复核文件校验](results/protocol_revision_v2/human_review/validate_review.py)、[元数据审计和上游投影源码](results/protocol_revision_v2/metadata_sources/)、[早期 OCR 版本](results/sparse_v1/ocr_revision0/)、[离线字幕指标依赖](results/analysis_v2/deps/pycocoevalcap/)，以及 analysis_v2 的[命令执行与日志包装脚本](results/analysis_v2/supplemental_runtime/operations/execute_logged.py)。

## 共享模块

统计方法：解析顶层 273 个脚本（含测试）里的 `import` 和 `from … import …` 语句，同一个脚本导入同一个模块只算一次，不计自己导入自己、第三方包和运行时动态加载。共有 156 个本地模块被其他脚本导入过，下表列出其中至少被三个脚本导入的 84 个。

| 模块 | 导入它的脚本数 | 用途 |
| --- | ---: | --- |
| [vsi_v1_scoring.py](vsi_v1_scoring.py) | 34 | VSI-Bench 官方评分规则：选项解析、数值 MRA 和按任务平均。 |
| [run.py](run.py) | 30 | 单题入口：读取准备好的样例，选帧、构造请求、解析回答并给样例打分。 |
| [vsi_v2_inputs.py](vsi_v2_inputs.py) | 18 | 把原视频帧、编号帧或去编号帧和题目组装成 VSI-B 的请求，并冻结下来。 |
| [vsi_objlist_v1_inputs.py](vsi_objlist_v1_inputs.py) | 16 | 生成场景物体清单和两个模型要用的请求并冻结，同时检查输入里不含参考答案。 |
| [vsi_v2_runtime.py](vsi_v2_runtime.py) | 16 | 把 v1 的请求引擎接到 v2 的输入、输出目录、预算和试跑门槛上。 |
| [vsi_v1_analysis.py](vsi_v1_analysis.py) | 13 | 等全部请求结束后再读取答案，计算 VSI 各条件得分、配对区间、置换检验和 Holm 校正。 |
| [baseline_v1.py](baseline_v1.py) | 12 | 冻结 ScanQA 的样本、提示词和图像，跑 A/P 基线并检查记录是否完整。 |
| [count_scoring_v2.py](count_scoring_v2.py) | 10 | 解析数字和英文数量词，按预先定好的计数规则与参考答案比对。 |
| [keyframe_experiment.py](keyframe_experiment.py) | 9 | 构造关键帧实验 A/B/C 的初答请求和两种复核请求，保存并校验每一格的记录。 |
| [vsi_reason_pilot_v1_inputs.py](vsi_reason_pilot_v1_inputs.py) | 9 | 为思考模式、清单和均匀抽帧试跑准备输入，并记录图像哈希。 |
| [vsi_v3_inputs.py](vsi_v3_inputs.py) | 9 | 从 v2 的冻结清单里挑出 v3 要用的条件，换成新模型后封存请求计划。 |
| [gpt4o_vsi_v1_workflow.py](gpt4o_vsi_v1_workflow.py) | 8 | 统筹 GPT-4o 实验：离线准备、定价试跑、校准、A/B 两部分运行和报告发布。 |
| [improve_v1_rules.py](improve_v1_rules.py) | 8 | 只看题目文字判断 ScanQA 题型，并做 S1 的确定性清洗。 |
| [routed_confirm_v1.py](routed_confirm_v1.py) | 8 | 路由器本体：按题目模板选距离、面积或尺寸的处理方法，条件不满足时退回看图答案。 |
| [router_v2_confirm_v1_inputs.py](router_v2_confirm_v1_inputs.py) | 8 | 选出两批留出题，并关联已有的基线和新场景的均匀帧请求。 |
| [vsi_reason_pilot_v1_runtime.py](vsi_reason_pilot_v1_runtime.py) | 8 | 接收流式返回的思考过程和最终回答，记录输出 token 和费用，检查试跑门槛。 |
| [vsi_v1_inputs.py](vsi_v1_inputs.py) | 8 | 分层抽题，准备按时间排序的图像，并冻结各条件的提示词和图像列表。 |
| [vsi_v1_runtime.py](vsi_v1_runtime.py) | 8 | 接入千问的请求引擎，检查注册状态、请求预算、重试和中间进度。 |
| [gpt4o_vsi_v1_phase2.py](gpt4o_vsi_v1_phase2.py) | 7 | 恢复 A/B 阶段之前，核对已发布的文件，并为 B 写入、核实方向预期。 |
| [gpt4o_vsi_v1_scoring.py](gpt4o_vsi_v1_scoring.py) | 7 | 封存 GPT-4o 的预测，完成开发集校准、路由器评分和跨帧编号评分。 |
| [keyframe_assets.py](keyframe_assets.py) | 7 | 排除用过的场景、挑选新问题，准备八帧拼图和对应的原图清单。 |
| [marker_removal.py](marker_removal.py) | 7 | 检测 GPT4Scene 的红色编号，用图像修复算法生成去掉编号的图。 |
| [routed_confirm_kimi_v1_revised.py](routed_confirm_kimi_v1_revised.py) | 7 | 按修订后的 Kimi 数值提示和解析规则冻结请求、记账并保存断点。 |
| [vsi_metric_confirm_v1_inputs.py](vsi_metric_confirm_v1_inputs.py) | 7 | 核对冻结的度量方法，为第一批留出题准备原帧请求和带工具提示的请求。 |
| [vsi_v2_analysis.py](vsi_v2_analysis.py) | 7 | 计算原帧与编号帧、去编号帧之间的配对差，报告等效检验和场景聚类区间。 |
| [factors_v1.py](factors_v1.py) | 6 | 从 P 配置派生出编号、BEV 和帧数的各种组合，并生成去编号输入。 |
| [fetch_sample.py](fetch_sample.py) | 6 | 用 HTTP 范围请求只读取公开 ZIP 里需要的文件，取得样例的 BEV 和均匀抽取的带编号帧。 |
| [gpt4o_vsi_v1_live_guard.py](gpt4o_vsi_v1_live_guard.py) | 6 | 在 GPT-4o 请求发出前后监测实际费用和异常回答，满足停止条件时叫停。 |
| [gpt4o_vsi_v1_word_parser.py](gpt4o_vsi_v1_word_parser.py) | 6 | 解析英文数词和普通数字，把范围、多词表达和拒答单独归类。 |
| [metric_tool_check_v1.py](metric_tool_check_v1.py) | 6 | 用轴对齐框计算物体间距、最长边和水平投影的凸包面积。 |
| [metric_tool_check_v2.py](metric_tool_check_v2.py) | 6 | 把题目里的类别和预测标签对齐，合并重叠的实例，再用唯一分量或最大分量算出工具答案。 |
| [objlist_v1.py](objlist_v1.py) | 6 | 用预测的 3D 框生成去重后的物体清单，写成包含类别、位置和尺寸的文字提示。 |
| [routed_confirm_v1_inputs.py](routed_confirm_v1_inputs.py) | 6 | 把两批题的图像、尺寸清单和历史回答与路由器规则绑在一起并冻结。 |
| [spatial_scoring.py](spatial_scoring.py) | 6 | 给短语形式的空间回答评分：统一单复数，做词元匹配和几种不同口径的匹配。 |
| [vsi_objlist_v1_runtime.py](vsi_objlist_v1_runtime.py) | 6 | 为双模型清单实验配置费用、停止条件、重试和分阶段检查。 |
| [analysis_v2_analysis.py](analysis_v2_analysis.py) | 5 | 对 ScanQA 消融和思考模式做配对分析，并补报预测和参考经过同样清洗后的 EM@1。 |
| [factors_v1_experiment.py](factors_v1_experiment.py) | 5 | 为七个新增条件冻结测试格，核对计划后按预算断点运行。 |
| [gpt4o_v1_inputs.py](gpt4o_v1_inputs.py) | 5 | 照着千问的条件准备 GPT-4o 请求，检查图像和文字内容是否一致。 |
| [gpt4o_vsi_v1_numeric_guard.py](gpt4o_vsi_v1_numeric_guard.py) | 5 | 启用数字格式要求后，把额外的兼容性探测也计入费用监测。 |
| [routed_confirm_kimi_v1_calibration.py](routed_confirm_kimi_v1_calibration.py) | 5 | 给已封存的开发集预测评分，冻结面积系数和尺寸题是否附清单的决定。 |
| [vsi_metric_confirm_v2_analysis.py](vsi_metric_confirm_v2_analysis.py) | 5 | 计算新场景上工具替答和工具提示两种做法的配对效应，并合并两批结果。 |
| [vsi_metric_confirm_v2_inputs.py](vsi_metric_confirm_v2_inputs.py) | 5 | 按完整扫描 ID 整理新场景的预测清单，准备均匀抽帧和带提示的条件。 |
| [analysis_v2_experiment.py](analysis_v2_experiment.py) | 4 | 沿用基线协议，冻结图像和请求哈希，运行消融和思考模式实验。 |
| [factors_v1_prepare.py](factors_v1_prepare.py) | 4 | 在原始分辨率下去掉编号，汇总残留检测结果，并生成前后对照拼图。 |
| [fresh_validation_assets.py](fresh_validation_assets.py) | 4 | 排除用过的场景，为 fresh40 挑选、下载并校验冻结输入。 |
| [gpt4o_vsi_v1_transport.py](gpt4o_vsi_v1_transport.py) | 4 | 管理 OpenAI 请求的费用预留、速率、重试、最终状态和断点。 |
| [improve_v1_prepare.py](improve_v1_prepare.py) | 4 | （据代码推断）冻结开发集的样本和图片，并按新的题型规则重新整理基线结果。 |
| [integration_protocol.py](integration_protocol.py) | 4 | 解析“增加”“减少”“合并”等复核声明，检查引用的图像和证据字段。 |
| [keyframe_analysis.py](keyframe_analysis.py) | 4 | 校验关键帧实验的输出，按条件计算准确率、改对与改错的题数，以及完整成本。 |
| [objlist_v1_experiment.py](objlist_v1_experiment.py) | 4 | 按冻结清单构造 L1–L4 各格，复用 analysis_v2 的请求和预算引擎。 |
| [paired_experiment.py](paired_experiment.py) | 4 | 跑十道题的配对试验：只给拼图，对比拼图加 BEV，每格只发一次请求。 |
| [routed_confirm_kimi_v1.py](routed_confirm_kimi_v1.py) | 4 | 在开发题上检查 Kimi 能否接收多张图、参数是否生效、思考是否关闭，以及答案格式。 |
| [routed_confirm_kimi_v1_confirmation.py](routed_confirm_kimi_v1_confirmation.py) | 4 | 准备 Kimi 的留出集请求，先封存回答，再用两套解析器评估路由器。 |
| [sparse_v1_runtime.py](sparse_v1_runtime.py) | 4 | 为两个模型分别记账，运行稀疏编号条件并保存断点。 |
| [vsi_reason_pilot_v1_amended.py](vsi_reason_pilot_v1_amended.py) | 4 | 固定思考条件的子集，在已有记录上继续运行，执行修订后的预算。 |
| [vsi_reason_pilot_v1_analysis.py](vsi_reason_pilot_v1_analysis.py) | 4 | 分析思考、清单和均匀帧各条件的配对增益、交互作用和成本。 |
| [vsi_v2_frames.py](vsi_v2_frames.py) | 4 | 避开编号区域，用 SSIM 把原视频帧和 GPT4Scene 的帧对齐，并准备输入图像。 |
| [vsi_v3_analysis.py](vsi_v3_analysis.py) | 4 | 沿用官方评分，计算 v3 的编号效应，并与 v2 比较两个模型的差异。 |
| [vsi_v3_runtime.py](vsi_v3_runtime.py) | 4 | 适配 v3 模型的价格和接口，沿用原来的请求、重试和断点规则。 |
| [vsi_v3_select_available.py](vsi_v3_select_available.py) | 4 | 依次检查第二组候选模型：能否接收多张图、回答能否解析、思考开关和采样参数。 |
| [baseline_v1_score.py](baseline_v1_score.py) | 3 | 用上游的 ScanQA 指标，离线计算 A 与 P 的配对结果。 |
| [gpt4o_vsi_v1_direction.py](gpt4o_vsi_v1_direction.py) | 3 | 用已封存的 B 部分分数核对 69 分的方向预期，并生成说明。 |
| [gpt4o_vsi_v1_inputs.py](gpt4o_vsi_v1_inputs.py) | 3 | 与历史千问输入逐项比对，离线编码 GPT-4o 的图像并冻结请求哈希。 |
| [gpt4o_vsi_v1_rate_guard.py](gpt4o_vsi_v1_rate_guard.py) | 3 | 按修订四分组统计回答格式，需要时暂停，并结清已经发出的请求。 |
| [gpt4o_vsi_v1_rate_preflight.py](gpt4o_vsi_v1_rate_preflight.py) | 3 | 把修订四与历史试跑、价格和请求账本对应起来，生成恢复运行前的记录。 |
| [gpt4o_vsi_v1_rate_run.py](gpt4o_vsi_v1_rate_run.py) | 3 | 按修订四恢复实验，记录拒答类型，检查面积系数的拟合条件。 |
| [gpt4o_vsi_v1_v5_guard.py](gpt4o_vsi_v1_v5_guard.py) | 3 | 按修订五的规则，根据组大小、拒答率和有效回答数判断是否停止。 |
| [gpt4o_vsi_v1_v5_supplement.py](gpt4o_vsi_v1_v5_supplement.py) | 3 | 用封存的回答和原评分生成补充统计：拒答率、已作答子集、按候选数分组的结果。 |
| [gpt4o_vsi_v1_word_gate.py](gpt4o_vsi_v1_word_gate.py) | 3 | 离线重新解析已收到的探测回答，再检查数字协议下的定价试跑。 |
| [gpt4o_vsi_v1_word_guard.py](gpt4o_vsi_v1_word_guard.py) | 3 | 在英文数词修订下检查定价试跑的门槛，例如无法解析和截断。 |
| [ledger_protocol.py](ledger_protocol.py) | 3 | 解析并核查 E 条件报告的实例、引用的帧、调整方向和计数。 |
| [modification_acceptance.py](modification_acceptance.py) | 3 | 只用历史输出回放“接受还是拒绝修改答案”的规则，评估它在开发集上的收益。 |
| [offline_fusion_v1.py](offline_fusion_v1.py) | 3 | 在开发集上离线比较三种做法：按场景校正、工具与模型融合、候选选择。 |
| [routed_confirm_kimi_v1_development.py](routed_confirm_kimi_v1_development.py) | 3 | 冻结 Kimi 的开发集请求，根据实际用量和回答格式决定能否开始校准。 |
| [routed_confirm_q3_v1_inputs.py](routed_confirm_q3_v1_inputs.py) | 3 | 逐项核对 q3 的校正系数、历史基线和已有留出题的输入，然后冻结。 |
| [router_v2_confirm_v1_runtime.py](router_v2_confirm_v1_runtime.py) | 3 | 管理双模型的相对距离试跑：联合预算、请求断点和收尾检查。 |
| [sparse_v1_ocr.py](sparse_v1_ocr.py) | 3 | 用模板识别红色圆点里的白色数字，并找出分不开的重叠编号。 |
| [sparse_v1_predictions.py](sparse_v1_predictions.py) | 3 | 根据 Mask3D 元数据和题目文字，挑选场景级或与问题相关的稀疏编号。 |
| [spatial_assets.py](spatial_assets.py) | 3 | 为非计数的空间题识别题型、排除用过的场景，并冻结图像清单。 |
| [vsi_metric_confirm_v1_runtime.py](vsi_metric_confirm_v1_runtime.py) | 3 | 为第一批度量确证配置双模型请求、费用和试跑门槛。 |
| [vsi_metric_confirm_v2_runtime.py](vsi_metric_confirm_v2_runtime.py) | 3 | 为新场景的均匀帧输入配置双模型请求、费用和停止规则。 |
| [vsi_reason_pilot_v1_amended_analysis.py](vsi_reason_pilot_v1_amended_analysis.py) | 3 | 分别在修订后的配对子集和全部题目上核算收益、思考用量和成本。 |
| [vsi_v2_prepare.py](vsi_v2_prepare.py) | 3 | 在旧实验的同一批场景里挑选新题，并解压所需场景的视频。 |
| [vsi_v3_model_check.py](vsi_v3_model_check.py) | 3 | 用已有的试跑问题和同样的 32 张图，检查候选模型的接口是否兼容。 |

## 目录顶层的其他文件

[console_restriction.png](console_restriction.png) 和 [console_restriction_after_retry.png](console_restriction_after_retry.png) 是早期阿里云 Model Studio 香港控制台的截图：界面提示“部分功能使用受限”，重试之后仍是同样的风控提示。这两个文件的扩展名是 PNG，实际是 JPEG 编码。

[fetch_report.json](fetch_report.json) 是 [fetch_sample.py](fetch_sample.py) 下载样例时留下的回执，记录了对公开 GPT4Scene ZIP 读取了哪些范围、选了哪些路径、文件校验结果和传输量。那一次为场景 `scene0011_00` 从准备好的 32 个候选位置中抽取了 8 张带编号帧，并取得 1 张 BEV，没有下载整个 ZIP。

## 运行全部测试

仓库整理前后，分别在独立的工作树里跑了全部 109 个跟踪的测试文件（其中 3 个在子目录里），两边结果相同：**854 项通过、4 项失败、0 项收集错误**。测试按文件逐个启动，避免不同实验里同名模块的导入状态互相干扰。注意：直接运行归档的 [GPT-4o 测试驱动](gpt4o_vsi_v1_tests.py) 只会找顶层的测试文件，而且会往结果目录里写日志。

**环境。** 验证时用的是 Python 3.12.4、pytest 9.2.0、[实验依赖](../../requirements-experiments.txt)和 opencv-python-headless 5.0.0.93，Java 是 arm64 的 Temurin 21.0.3（`java -version` 的输出）。另外，有三项评分资源必须放在代码指定的位置：

| 目标位置（相对本目录） | 内容与版本 |
|---|---|
| `results/baseline_v1/deps/` | pycocoevalcap 1.2 完整评分包，含 `bleu/bleu.py`、tokenizer 和 METEOR 的 JAR。 |
| `results/vsi_v2/deps/` | scikit-image 0.26.0（导入名 `skimage`）和 lazy-loader 0.6。 |
| `results/vsi_v1/local_data/official_vsibench_utils.py` | 上游 commit `51e089c3ae69b9435e9489058610f5b3964c56a8` 的评分文件，SHA256 为 `aac580331be9e4c5e40db38341d67e5f478ec5fa05a3dfe2517e117240d0019e`。[上游原件](https://github.com/vision-x-nyu/thinking-in-space/blob/51e089c3ae69b9435e9489058610f5b3964c56a8/lmms_eval/tasks/vsibench/utils.py) |

**第一次安装。** 在单独检出的测试副本里建一个虚拟环境。手边没有现成缓存的话，先准备一个本地 wheel 目录 `WHEELHOUSE`（放与本机平台匹配的依赖包）和一份上游源码 `VSI_SOURCE`。下面的命令从这些本地资源安装依赖，并把三项评分资源放到代码要求的位置。Java 需要另外安装，验证时用的是 Temurin 21。

```bash
# 在独立测试检出的 work/gpt4scene_smoke 中；WHEELHOUSE 指向本地 wheel 目录。
python -m pip install --no-index --find-links "$WHEELHOUSE" -r ../../requirements-experiments.txt \
    pytest==9.2.0 opencv-python-headless==5.0.0.93 scikit-image==0.26.0 lazy-loader==0.6
python -m pip install --no-index --find-links "$WHEELHOUSE" --no-deps \
    --target results/baseline_v1/deps pycocoevalcap==1.2
python -m pip install --no-index --find-links "$WHEELHOUSE" --no-deps \
    --target results/vsi_v2/deps scikit-image==0.26.0 lazy-loader==0.6
# VSI_SOURCE 指向已备好的 vision-x-nyu/thinking-in-space 本地 Git 仓库。
mkdir -p results/vsi_v1/local_data
git -C "$VSI_SOURCE" show \
    51e089c3ae69b9435e9489058610f5b3964c56a8:lmms_eval/tasks/vsibench/utils.py \
    > results/vsi_v1/local_data/official_vsibench_utils.py
printf '%s  %s\n' aac580331be9e4c5e40db38341d67e5f478ec5fa05a3dfe2517e117240d0019e \
    results/vsi_v1/local_data/official_vsibench_utils.py | shasum -a 256 -c -
java -version
```

**运行。** 准备好之后，在断网的机器或没有网络的容器里用 Bash 执行下面的脚本，当前目录是测试副本里的 `work/gpt4scene_smoke/`。先设置两个变量：`ARCHIVE_SMOKE` 指向原项目里存有三项资源的同名目录，`TEST_PYTHON` 指向准备好的解释器，例如原项目下的 `results/gpt4o_v1/deps/venv/bin/python`。如果三项资源已经放进测试副本，设置好 `TEST_PYTHON` 后从校验哈希那一步开始即可。

```bash
set -e
: "${ARCHIVE_SMOKE:?请指定原项目 work/gpt4scene_smoke 的绝对路径}"
: "${TEST_PYTHON:?请指定测试解释器的绝对路径}"
for rel in results/baseline_v1/deps results/vsi_v2/deps results/vsi_v1/local_data/official_vsibench_utils.py; do
    test -e "$ARCHIVE_SMOKE/$rel"
    if [[ ! -e "$rel" && ! -L "$rel" ]]; then
        mkdir -p "$(dirname "$rel")"
        ln -s "$ARCHIVE_SMOKE/$rel" "$rel"
    fi
done
printf '%s  %s\n' aac580331be9e4c5e40db38341d67e5f478ec5fa05a3dfe2517e117240d0019e \
    results/vsi_v1/local_data/official_vsibench_utils.py | shasum -a 256 -c -
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYTHONPATH="$PWD/gpt4o_vsi_v1_test_support:$PWD"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 GIT_NO_LAZY_FETCH=1
unset OPENAI_API_KEY DASHSCOPE_API_KEY
"$TEST_PYTHON" -B - <<'PY'
import collections
import os
import pathlib
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

assert getattr(sys, 'gpt4o_vsi_test_guards', False), '实验离线保护未加载'
files = subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0')
files = sorted(f for f in files if f and pathlib.Path(f).match('test_*.py'))
assert files, '未发现跟踪的测试'
child = """
import os, sys
assert getattr(sys, 'gpt4o_vsi_test_guards', False)
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto', 'socket.sendmsg'):
        raise PermissionError('offline')
    if event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):
        name = os.path.basename(os.path.normpath(os.fsdecode(args[0])))
        if name.startswith('.env') and (args[2] & os.O_ACCMODE) != os.O_WRONLY:
            raise PermissionError('configuration files are read-protected')
sys.addaudithook(guard)
import pytest
raise SystemExit(pytest.main(sys.argv[1:]))
"""
counts = collections.Counter()
bad = False
with tempfile.TemporaryDirectory() as tmp:
    for i, path in enumerate(files):
        xml = pathlib.Path(tmp) / f'{i}.xml'
        proc = subprocess.run([sys.executable, '-B', '-c', child, '-q', '-p',
            'no:cacheprovider', '--rootdir=.', '--tb=no', f'--junitxml={xml}', path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        bad |= proc.returncode != 0
        if not xml.is_file():
            print(path, '没有产生测试回执', proc.returncode)
            bad = True
            continue
        for node in ET.parse(xml).iter('testcase'):
            status = next((tag for tag in ('failure','error','skipped')
                           if node.find(tag) is not None), 'passed')
            counts[status] += 1
            if status != 'passed':
                print(status, path, node.get('name'))
print(len(files), '个文件', dict(counts))
raise SystemExit(int(bad))
PY
```

因为脚本禁止读取配置文件，下面 4 项会失败，这是预期结果，脚本也因此以非零状态退出。

| 测试文件 | 用例 |
| --- | --- |
| `test_smoke.py` | `test_default_config_prefers_local_and_falls_back_to_env` |
| `test_smoke.py` | `test_config_values_are_literal_and_environment_overrides_file` |
| `test_smoke.py` | `test_dry_run_uses_default_config_without_network_or_key` |
| `test_objlist_v1_finalize.py` | `test_candidates_allow_only_new_code_and_results_excluding_sensitive_caches` |

前三项要读回测试自己创建的临时配置，第四项在清理一个名为 `.env` 的临时目录时碰到了读取保护。最初缺少评分资源时，还出现过 3 个 pycocoevalcap 失败、4 个官方评分文件初始化错误和 1 个 skimage 模块收集错误，补齐资源后都消失了。
