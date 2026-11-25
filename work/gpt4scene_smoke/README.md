# 实验代码地图

本目录顶层平铺 273 个 Python 文件，其中 106 个是测试。多数文件以实验名作前缀，对应[结果总索引](results/README.md)中的归档目录。脚本按模块名互相导入，按 `Path(__file__)` 寻找数据和结果，冻结清单还记录了原始路径和文件哈希。

**归档保护。** 静态检查了本项目顶层可直接运行的 Python 脚本。有 **137 个入口**在至少一种子命令或运行方式下会默认向此前核查的 33 个档案目录之一写文件，其中 1 个写测试日志。例如，`run.py prepare` 省略 `--output` 会写入 `results/scanqa_scene0011_00_q0/`；`modification_acceptance.py` 省略 `--out` 会写入 `results/modification_acceptance/`。查阅用已有记录即可。回放时必须显式指定新的输出目录；输出路径写死的脚本请勿在保存档案的工作树重跑。若误写已跟踪的档案文件，先在仓库根目录用 `git status --short` 确认具体路径，确认只需丢弃该文件的误改后，执行 `git restore -- <该文件路径>`。

查最终方法可先看[题型路由和回退规则](routed_confirm_v1.py)、[工具距离与实例合并](metric_tool_check_v2.py)、[融合与候选选择](offline_fusion_v1.py)，再对照[两批留出题的评估代码](routed_confirm_v1_analysis.py)。方法和指标的定义见[实验惯例](../../docs/experiment_conventions.md)。

## 按实验分组

第一列链接到该实验的只读档案。`inputs` / `assets` 准备输入，`runtime` / `experiment` 执行请求，`workflow` 串联步骤，`analysis` / `scoring` 分析或评分。链接名以 `…` 开头时，前面省略本行实验名，在测试列还省略 `test_`。

| 实验与结果 | 脚本 | 测试 |
| --- | --- | --- |
| [scanqa_scene0011_00_q0](results/scanqa_scene0011_00_q0/)<br>单题冒烟 | [fetch_sample.py](fetch_sample.py) · [run.py](run.py) | [test_smoke.py](test_smoke.py) |
| [paired10](results/paired10/)<br>拼图与 BEV | [paired_experiment.py](paired_experiment.py) | [test_paired_experiment.py](test_paired_experiment.py) |
| [count_diagnostic12](results/count_diagnostic12/)<br>计数诊断 | [count_diagnostic.py](count_diagnostic.py) | [test_count_diagnostic.py](test_count_diagnostic.py) |
| [object_verify15](results/object_verify15/)<br>单条对象证据核验 | [analyze_object_verify.py](analyze_object_verify.py) · [object_verify.py](object_verify.py) | [test_object_analysis.py](test_object_analysis.py) · [test_object_verify.py](test_object_verify.py) |
| [protocol_revision_v2](results/protocol_revision_v2/)<br>对象协议与人工复核 | [build_human_review_packet.py](build_human_review_packet.py) · [object_protocol_v2.py](object_protocol_v2.py) | [test_human_review_packet.py](test_human_review_packet.py) · [test_object_protocol_v2.py](test_object_protocol_v2.py) |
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
| [router_v2_confirm_v1](results/router_v2_confirm_v1/)<br>两个新组件的留出检验 | […_amended.py](router_v2_confirm_v1_amended.py) · […_amended_analysis.py](router_v2_confirm_v1_amended_analysis.py) · […_analysis.py](router_v2_confirm_v1_analysis.py)<br>[…_inputs.py](router_v2_confirm_v1_inputs.py) · […_runtime.py](router_v2_confirm_v1_runtime.py) | [test_router_v2_confirm_v1.py](test_router_v2_confirm_v1.py) · […_amended.py](test_router_v2_confirm_v1_amended.py) · […_amended_analysis.py](test_router_v2_confirm_v1_amended_analysis.py)<br>[…_analysis.py](test_router_v2_confirm_v1_analysis.py) |
| [routed_confirm_kimi_v1](results/routed_confirm_kimi_v1/)<br>Kimi 路由器重复 | [routed_confirm_kimi_v1.py](routed_confirm_kimi_v1.py) · […_calibration.py](routed_confirm_kimi_v1_calibration.py) · […_confirmation.py](routed_confirm_kimi_v1_confirmation.py)<br>[…_development.py](routed_confirm_kimi_v1_development.py) · […_pilot_report.py](routed_confirm_kimi_v1_pilot_report.py) · […_report.py](routed_confirm_kimi_v1_report.py)<br>[…_revised.py](routed_confirm_kimi_v1_revised.py) · […_transport.py](routed_confirm_kimi_v1_transport.py) · […_workflow.py](routed_confirm_kimi_v1_workflow.py) | [test_routed_confirm_kimi_v1.py](test_routed_confirm_kimi_v1.py) · […_confirmation.py](test_routed_confirm_kimi_v1_confirmation.py) · […_development.py](test_routed_confirm_kimi_v1_development.py)<br>[…_pilot_report.py](test_routed_confirm_kimi_v1_pilot_report.py) · […_revised.py](test_routed_confirm_kimi_v1_revised.py) · […_transport.py](test_routed_confirm_kimi_v1_transport.py)<br>[…_workflow.py](test_routed_confirm_kimi_v1_workflow.py) |
| [gpt4o_vsi_v1](results/gpt4o_vsi_v1/)<br>GPT-4o 路由器和编号 | […_direction.py](gpt4o_vsi_v1_direction.py) · […_inputs.py](gpt4o_vsi_v1_inputs.py) · […_live_guard.py](gpt4o_vsi_v1_live_guard.py)<br>[…_numeric_gate.py](gpt4o_vsi_v1_numeric_gate.py) · […_numeric_guard.py](gpt4o_vsi_v1_numeric_guard.py) · […_numeric_run.py](gpt4o_vsi_v1_numeric_run.py)<br>[…_phase2.py](gpt4o_vsi_v1_phase2.py) · […_probe.py](gpt4o_vsi_v1_probe.py) · […_rate_guard.py](gpt4o_vsi_v1_rate_guard.py)<br>[…_rate_preflight.py](gpt4o_vsi_v1_rate_preflight.py) · […_rate_run.py](gpt4o_vsi_v1_rate_run.py) · […_scoring.py](gpt4o_vsi_v1_scoring.py)<br>[…_tests.py](gpt4o_vsi_v1_tests.py) · […_transport.py](gpt4o_vsi_v1_transport.py) · […_v5_guard.py](gpt4o_vsi_v1_v5_guard.py)<br>[…_v5_preflight.py](gpt4o_vsi_v1_v5_preflight.py) · […_v5_run.py](gpt4o_vsi_v1_v5_run.py) · […_v5_supplement.py](gpt4o_vsi_v1_v5_supplement.py)<br>[…_v6_guard.py](gpt4o_vsi_v1_v6_guard.py) · […_v6_preflight.py](gpt4o_vsi_v1_v6_preflight.py) · […_v6_run.py](gpt4o_vsi_v1_v6_run.py)<br>[…_v6_transport.py](gpt4o_vsi_v1_v6_transport.py) · […_word_gate.py](gpt4o_vsi_v1_word_gate.py) · […_word_guard.py](gpt4o_vsi_v1_word_guard.py)<br>[…_word_parser.py](gpt4o_vsi_v1_word_parser.py) · […_words_run.py](gpt4o_vsi_v1_words_run.py) · […_workflow.py](gpt4o_vsi_v1_workflow.py) | […_direction.py](test_gpt4o_vsi_v1_direction.py) · […_inputs.py](test_gpt4o_vsi_v1_inputs.py) · […_live_guard.py](test_gpt4o_vsi_v1_live_guard.py)<br>[…_numeric_gate.py](test_gpt4o_vsi_v1_numeric_gate.py) · […_numeric_guard.py](test_gpt4o_vsi_v1_numeric_guard.py) · […_numeric_run.py](test_gpt4o_vsi_v1_numeric_run.py)<br>[…_rate_guard.py](test_gpt4o_vsi_v1_rate_guard.py) · […_rate_preflight.py](test_gpt4o_vsi_v1_rate_preflight.py) · […_rate_run.py](test_gpt4o_vsi_v1_rate_run.py)<br>[…_scoring.py](test_gpt4o_vsi_v1_scoring.py) · […_transport.py](test_gpt4o_vsi_v1_transport.py) · […_v5_guard.py](test_gpt4o_vsi_v1_v5_guard.py)<br>[…_v5_run.py](test_gpt4o_vsi_v1_v5_run.py) · […_v5_supplement.py](test_gpt4o_vsi_v1_v5_supplement.py) · […_v6_guard.py](test_gpt4o_vsi_v1_v6_guard.py)<br>[…_v6_run.py](test_gpt4o_vsi_v1_v6_run.py) · […_v6_transport.py](test_gpt4o_vsi_v1_v6_transport.py) · […_word_gate.py](test_gpt4o_vsi_v1_word_gate.py)<br>[…_word_guard.py](test_gpt4o_vsi_v1_word_guard.py) · […_word_parser.py](test_gpt4o_vsi_v1_word_parser.py) · […_words_run.py](test_gpt4o_vsi_v1_words_run.py)<br>[…_workflow.py](test_gpt4o_vsi_v1_workflow.py) |

### 早期工具

[count_scoring_v2.py](count_scoring_v2.py) 是多轮计数实验共用的离线评分器，处理英文数词、计数参考分歧以及无效回答。[test_count_scoring_v2.py](test_count_scoring_v2.py) 检查解析和评分规则。单题入口 [run.py](run.py) 和样例下载器 [fetch_sample.py](fetch_sample.py) 也被后续多个实验复用。

少数程序保存在子目录中。

- [analysis_v2 的剩余预算收尾脚本](operations/analysis_v2_finalize_usage60.py) 与[测试隔离钩子](gpt4o_vsi_v1_test_support/sitecustomize.py) 位于相应支持目录。
- [GPT-4o 作答格式统计](results/gpt4o_vsi_v1/posthoc_format.py)、[逐题分解](results/gpt4o_vsi_v1/posthoc_decomposition.py)及其[格式测试](results/gpt4o_vsi_v1/test_posthoc_format.py)、[分解测试](results/gpt4o_vsi_v1/test_posthoc_decomposition.py)与对应报告同存。
- 千问与 GPT-4o 的英文数词对照使用 [rescore.py](results/qwen_posthoc_format/rescore.py) 按两套解析规则重算编号效应，[report.py](results/qwen_posthoc_format/report.py) 生成报告，[test_rescore.py](results/qwen_posthoc_format/test_rescore.py) 检查解析与计分。
- [人工核查文件校验](results/protocol_revision_v2/human_review/validate_review.py)、[元数据审计和上游投影源码](results/protocol_revision_v2/metadata_sources/)、[早期 OCR 版本](results/sparse_v1/ocr_revision0/)和[离线字幕指标依赖](results/analysis_v2/deps/pycocoevalcap/)随各自实验归档。

## 共享模块

对顶层 273 个跟踪脚本（含测试）的 Python AST 提取直接的 `import` 和 `from … import …`。每个导入方对同一模块只计一次，排除自引用、第三方包和运行时动态加载。156 个本地模块出现在其他脚本的静态导入中，其中下列 84 个至少有三个导入方。

| 模块 | 导入它的脚本数 | 用途 |
| --- | ---: | --- |
| [vsi_v1_scoring.py](vsi_v1_scoring.py) | 34 | 复用 VSI-Bench 官方的选项解析、数值 MRA 和任务平均规则。 |
| [run.py](run.py) | 30 | 读取准备好的样例，选帧、构造视觉请求、解析回答并计算样例得分。 |
| [vsi_v2_inputs.py](vsi_v2_inputs.py) | 18 | 将原视频帧、编号帧或去编号帧与问题绑定为 VSI-B 的冻结请求。 |
| [vsi_objlist_v1_inputs.py](vsi_objlist_v1_inputs.py) | 16 | 构建场景物体清单和两个模型使用的冻结请求，校验输入不含参考答案。 |
| [vsi_v2_runtime.py](vsi_v2_runtime.py) | 16 | 将 v1 请求引擎接到 v2 的输入、输出位置、预算和试跑门槛。 |
| [vsi_v1_analysis.py](vsi_v1_analysis.py) | 13 | 在请求全部结束后读取答案，计算 VSI 条件得分、配对区间、置换检验和 Holm 校正。 |
| [baseline_v1.py](baseline_v1.py) | 12 | 冻结 ScanQA 样本、提示词和图像，执行 A/P 基线并检查完整性。 |
| [count_scoring_v2.py](count_scoring_v2.py) | 10 | 解析数字及英文数量表达，按预先规定的计数规则匹配参考答案。 |
| [keyframe_experiment.py](keyframe_experiment.py) | 9 | 构造关键帧 A/B/C 的初答与两种复核请求，保存并校验每格记录。 |
| [vsi_reason_pilot_v1_inputs.py](vsi_reason_pilot_v1_inputs.py) | 9 | 准备思考模式、清单及均匀抽帧试跑的输入和图像哈希。 |
| [vsi_v3_inputs.py](vsi_v3_inputs.py) | 9 | 从 v2 冻结清单挑出 v3 条件，替换模型并封存请求计划。 |
| [gpt4o_vsi_v1_workflow.py](gpt4o_vsi_v1_workflow.py) | 8 | 编排 GPT-4o 的离线准备、定价试跑、校准、A/B 运行及报告发布。 |
| [improve_v1_rules.py](improve_v1_rules.py) | 8 | 只根据题目文本判断 ScanQA 题型，并执行 S1 确定性清洗。 |
| [routed_confirm_v1.py](routed_confirm_v1.py) | 8 | 根据题目模板选择距离、面积或尺寸处理方法，按规则回退看图答案。 |
| [router_v2_confirm_v1_inputs.py](router_v2_confirm_v1_inputs.py) | 8 | 选择两批留出题，关联既有基线及新场景的均匀帧请求。 |
| [vsi_reason_pilot_v1_runtime.py](vsi_reason_pilot_v1_runtime.py) | 8 | 收集流式思考和最终回答，记录输出 token 与费用，检查试跑门槛。 |
| [vsi_v1_inputs.py](vsi_v1_inputs.py) | 8 | 分层选题并准备时序图像，冻结各条件使用的提示和图像列表。 |
| [vsi_v1_runtime.py](vsi_v1_runtime.py) | 8 | 接入千问请求引擎，检查注册状态、请求预算、重试及中间进度。 |
| [gpt4o_vsi_v1_phase2.py](gpt4o_vsi_v1_phase2.py) | 7 | 恢复 A/B 阶段前验证已发布的工件，为 B 写入并核实方向预期。 |
| [gpt4o_vsi_v1_scoring.py](gpt4o_vsi_v1_scoring.py) | 7 | 封存 GPT-4o 预测，完成开发校准、路由器与跨帧编号评分。 |
| [keyframe_assets.py](keyframe_assets.py) | 7 | 排除旧场景、选择新问题，准备八帧拼图及对应原图清单。 |
| [marker_removal.py](marker_removal.py) | 7 | 检测 GPT4Scene 红色编号并用修复算法生成去编号图。 |
| [routed_confirm_kimi_v1_revised.py](routed_confirm_kimi_v1_revised.py) | 7 | 应用 Kimi 数值提示与解析修订，冻结请求、记账并保存断点。 |
| [vsi_metric_confirm_v1_inputs.py](vsi_metric_confirm_v1_inputs.py) | 7 | 校验冻结的度量方法，准备首批留出题的原帧及带工具提示请求。 |
| [vsi_v2_analysis.py](vsi_v2_analysis.py) | 7 | 计算原帧与编号、去编号条件的配对差，报告等效检验和场景聚类区间。 |
| [factors_v1.py](factors_v1.py) | 6 | 从 P 配置派生各编号、BEV 和帧数组合并生成去编号输入。 |
| [fetch_sample.py](fetch_sample.py) | 6 | 用 HTTP 范围请求读取公开 ZIP 的指定成员，获取样例 BEV 与均匀抽取的标记帧。 |
| [gpt4o_vsi_v1_live_guard.py](gpt4o_vsi_v1_live_guard.py) | 6 | 在 GPT-4o 请求派发前后监测实测费用和异常回答的停止条件。 |
| [gpt4o_vsi_v1_word_parser.py](gpt4o_vsi_v1_word_parser.py) | 6 | 解析英文数词以及普通数字，单列范围、多词表达和拒答。 |
| [metric_tool_check_v1.py](metric_tool_check_v1.py) | 6 | 根据轴对齐框计算物体间距、最长边和水平投影凸包面积。 |
| [metric_tool_check_v2.py](metric_tool_check_v2.py) | 6 | 对齐问题类别与预测标签，合并重叠实例，计算唯一或最大分量的工具答案。 |
| [objlist_v1.py](objlist_v1.py) | 6 | 从预测 3D 框构建去重物体清单，生成分类别、位置和尺寸的文本提示。 |
| [routed_confirm_v1_inputs.py](routed_confirm_v1_inputs.py) | 6 | 将两批题的图像、尺寸清单及历史回答与路由器规则绑定并冻结。 |
| [spatial_scoring.py](spatial_scoring.py) | 6 | 对短语型空间回答做单复数归一、词元匹配与多种匹配评分。 |
| [vsi_objlist_v1_runtime.py](vsi_objlist_v1_runtime.py) | 6 | 为双模型清单实验适配费用、停止、重试和分阶段检查。 |
| [analysis_v2_analysis.py](analysis_v2_analysis.py) | 5 | 配对分析 ScanQA 消融和思考模式，补报参考同清洗的 EM@1。 |
| [factors_v1_experiment.py](factors_v1_experiment.py) | 5 | 为七个新增条件冻结测试格子，核验计划并按预算断点运行。 |
| [gpt4o_v1_inputs.py](gpt4o_v1_inputs.py) | 5 | 依照千问条件准备 GPT-4o 请求，审核图像与文本内容是否一致。 |
| [gpt4o_vsi_v1_numeric_guard.py](gpt4o_vsi_v1_numeric_guard.py) | 5 | 将启用数字格式要求后的额外兼容性探测纳入费用监测。 |
| [routed_confirm_kimi_v1_calibration.py](routed_confirm_kimi_v1_calibration.py) | 5 | 对已封存的开发预测评分，冻结面积系数及是否对尺寸题附清单。 |
| [vsi_metric_confirm_v2_analysis.py](vsi_metric_confirm_v2_analysis.py) | 5 | 为新场景的工具替答和提示方法计算配对效应，并合并两批结果。 |
| [vsi_metric_confirm_v2_inputs.py](vsi_metric_confirm_v2_inputs.py) | 5 | 按完整扫描 ID 构建新场景的预测清单，准备均匀抽帧与带提示条件。 |
| [analysis_v2_experiment.py](analysis_v2_experiment.py) | 4 | 延用基线协议，冻结图像与请求哈希，执行消融与思考模式实验。 |
| [factors_v1_prepare.py](factors_v1_prepare.py) | 4 | 在原始分辨率去编号，汇总残留检测并生成前后对照拼图。 |
| [fresh_validation_assets.py](fresh_validation_assets.py) | 4 | 排除先前用过的场景，为 fresh40 选择、下载并校验冻结输入。 |
| [gpt4o_vsi_v1_transport.py](gpt4o_vsi_v1_transport.py) | 4 | 管理 OpenAI 请求的费用预留、速率、重试、终结状态与断点。 |
| [improve_v1_prepare.py](improve_v1_prepare.py) | 4 | 据代码推断，冻结开发集样本与图片，并按新题型规则重新整理基线结果。 |
| [integration_protocol.py](integration_protocol.py) | 4 | 解析增、减、合并等复核声明，检查所引图像和证据字段。 |
| [keyframe_analysis.py](keyframe_analysis.py) | 4 | 校验关键帧实验的输出，按条件计算准确率、改对改错及完整成本。 |
| [objlist_v1_experiment.py](objlist_v1_experiment.py) | 4 | 按冻结清单构造 L1–L4 格子，复用 analysis_v2 请求和预算引擎。 |
| [paired_experiment.py](paired_experiment.py) | 4 | 运行十题的拼图对照与拼图加 BEV 配对试验，每格只发一次。 |
| [routed_confirm_kimi_v1.py](routed_confirm_kimi_v1.py) | 4 | 在开发题上核查 Kimi 的多图输入、参数、思考关闭及答案格式。 |
| [routed_confirm_kimi_v1_confirmation.py](routed_confirm_kimi_v1_confirmation.py) | 4 | 准备 Kimi 留出集，先封存回答，再按两套解析器评估路由器。 |
| [sparse_v1_runtime.py](sparse_v1_runtime.py) | 4 | 对两个模型分别记账、运行稀疏标记条件并保存断点。 |
| [vsi_reason_pilot_v1_amended.py](vsi_reason_pilot_v1_amended.py) | 4 | 固定思考子集，在既有记录基础上继续运行并执行修订预算。 |
| [vsi_reason_pilot_v1_analysis.py](vsi_reason_pilot_v1_analysis.py) | 4 | 分析思考、清单与均匀帧条件的配对增益、交互作用和成本。 |
| [vsi_v2_frames.py](vsi_v2_frames.py) | 4 | 在标号遮罩外用 SSIM 对齐原视频与 GPT4Scene 帧并准备输入图。 |
| [vsi_v3_analysis.py](vsi_v3_analysis.py) | 4 | 沿用官方评分，比较 v3 的编号效应及其与 v2 的模型间差异。 |
| [vsi_v3_runtime.py](vsi_v3_runtime.py) | 4 | 适配 v3 模型的价格与接口，沿用原请求、重试与断点规则。 |
| [vsi_v3_select_available.py](vsi_v3_select_available.py) | 4 | 对第二组候选模型按序核验多图输入、可解析性、思考开关和采样参数。 |
| [baseline_v1_score.py](baseline_v1_score.py) | 3 | 复用上游 ScanQA 指标，计算 A 与 P 的离线配对结果。 |
| [gpt4o_vsi_v1_direction.py](gpt4o_vsi_v1_direction.py) | 3 | 从已封存的 B 分数核对 69 分方向预期并生成说明。 |
| [gpt4o_vsi_v1_inputs.py](gpt4o_vsi_v1_inputs.py) | 3 | 比对历史千问输入，离线编码 GPT-4o 图像并冻结请求哈希。 |
| [gpt4o_vsi_v1_rate_guard.py](gpt4o_vsi_v1_rate_guard.py) | 3 | 在修订四下分组统计返回格式，触发暂停并结清已派发的尝试。 |
| [gpt4o_vsi_v1_rate_preflight.py](gpt4o_vsi_v1_rate_preflight.py) | 3 | 将修订四与历史试跑、价格和请求账本绑定，生成恢复前记录。 |
| [gpt4o_vsi_v1_rate_run.py](gpt4o_vsi_v1_rate_run.py) | 3 | 根据修订四恢复实验，记录拒答分类并检验面积系数拟合条件。 |
| [gpt4o_vsi_v1_v5_guard.py](gpt4o_vsi_v1_v5_guard.py) | 3 | 按修订五的组大小、拒答率和有效回答数执行停止判断。 |
| [gpt4o_vsi_v1_v5_supplement.py](gpt4o_vsi_v1_v5_supplement.py) | 3 | 从封存回答与原评分生成拒答率、已作答子集及候选数分组统计。 |
| [gpt4o_vsi_v1_word_gate.py](gpt4o_vsi_v1_word_gate.py) | 3 | 离线重判已收到的探测回答，随后检查数字协议的定价试跑。 |
| [gpt4o_vsi_v1_word_guard.py](gpt4o_vsi_v1_word_guard.py) | 3 | 在英文数词修订下检查无法解析、截断等定价试跑门槛。 |
| [ledger_protocol.py](ledger_protocol.py) | 3 | 解析并审计 E 条件报告的实例、引用帧、调整方向和计数。 |
| [modification_acceptance.py](modification_acceptance.py) | 3 | 仅用历史输出回放接受或拒绝答案修改的规则，评价开发集收益。 |
| [offline_fusion_v1.py](offline_fusion_v1.py) | 3 | 在开发集离线比较按场景校正、工具与模型融合、候选选择。 |
| [routed_confirm_kimi_v1_development.py](routed_confirm_kimi_v1_development.py) | 3 | 冻结 Kimi 开发集请求，按实测用量和格式判断是否开始校准。 |
| [routed_confirm_q3_v1_inputs.py](routed_confirm_q3_v1_inputs.py) | 3 | 将 q3 校正系数、历史基线与既有留出题的输入逐项核对并冻结。 |
| [router_v2_confirm_v1_runtime.py](router_v2_confirm_v1_runtime.py) | 3 | 管理双模型相对距离试跑、联合预算、请求断点及闭合检查。 |
| [sparse_v1_ocr.py](sparse_v1_ocr.py) | 3 | 用模板识别红色圆点内的白色数字，检测不可分离的重叠簇。 |
| [sparse_v1_predictions.py](sparse_v1_predictions.py) | 3 | 从 Mask3D 元数据和问题文字挑选场景级或问题相关的稀疏编号。 |
| [spatial_assets.py](spatial_assets.py) | 3 | 为非计数空间题识别题型、排除旧场景并冻结图像清单。 |
| [vsi_metric_confirm_v1_runtime.py](vsi_metric_confirm_v1_runtime.py) | 3 | 为首批度量确证适配双模型请求、费用和试跑门槛。 |
| [vsi_metric_confirm_v2_runtime.py](vsi_metric_confirm_v2_runtime.py) | 3 | 为新场景的均匀帧输入适配双模型请求、费用和停止规则。 |
| [vsi_reason_pilot_v1_amended_analysis.py](vsi_reason_pilot_v1_amended_analysis.py) | 3 | 在修订后的配对子集与全体题中分别核算收益、思考用量和成本。 |
| [vsi_v2_prepare.py](vsi_v2_prepare.py) | 3 | 选择与旧实验同场景的新题，并解压所需场景的视频。 |
| [vsi_v3_model_check.py](vsi_v3_model_check.py) | 3 | 用既有试跑问题及相同的 32 张图检查候选模型的接口兼容性。 |

## 顶层附件

[console_restriction.png](console_restriction.png) 与 [console_restriction_after_retry.png](console_restriction_after_retry.png) 记录早期阿里云 Model Studio 香港控制台的“部分功能使用受限”提示和重试后仍显示的同一风控提示。两份文件扩展名为 PNG，实际为 JPEG 编码。

[fetch_report.json](fetch_report.json) 是 [fetch_sample.py](fetch_sample.py) 的样例下载回执，记录公开 GPT4Scene ZIP 的目录范围读取、所选路径、文件校验和传输量。该次为场景 `scene0011_00` 从准备好的 32 个候选位置抽取 8 张带编号帧，并取得 1 张 BEV。下载未获取完整 ZIP。

## 运行全部测试

上次在整理前后的独立工作树各跑了 109 个跟踪的测试文件，含 3 个嵌套文件。两边均为 **854 项通过、4 项失败、0 项收集错误**。保留逐模块启动方式，以隔离不同实验中同名模块的导入状态。直接运行归档的 [GPT-4o 测试驱动](gpt4o_vsi_v1_tests.py) 只枚举顶层文件，并会在结果目录写日志。

**环境准备。** 本机验证使用 Python 3.12.4、pytest 9.2.0、[实验依赖](../../requirements-experiments.txt)及 opencv-python-headless 5.0.0.93。Java 已安装，`java -version` 显示 arm64 Temurin 21.0.3。三项评分资源需要放在代码指定的路径：

| 目标位置（相对本目录） | 内容与版本 |
|---|---|
| `results/baseline_v1/deps/` | pycocoevalcap 1.2 完整评分包，含 `bleu/bleu.py`、tokenizer 和 METEOR 的 JAR。 |
| `results/vsi_v2/deps/` | scikit-image 0.26.0（导入名 `skimage`）和 lazy-loader 0.6。 |
| `results/vsi_v1/local_data/official_vsibench_utils.py` | 上游 commit `51e089c3ae69b9435e9489058610f5b3964c56a8` 的评分文件，SHA256 为 `aac580331be9e4c5e40db38341d67e5f478ec5fa05a3dfe2517e117240d0019e`。[上游原件](https://github.com/vision-x-nyu/thinking-in-space/blob/51e089c3ae69b9435e9489058610f5b3964c56a8/lmms_eval/tasks/vsibench/utils.py) |

**初次安装。** 在独立测试检出内使用虚拟环境。如果手边没有下述现成缓存，先准备本地 wheel 仓库 `WHEELHOUSE`（包含与目标平台匹配的依赖）和上游源码检出 `VSI_SOURCE`。下列命令从本地资源安装，并把三项评分资源放到代码要求的位置。Java 运行时需要单独安装，在本机使用的是 Temurin 21。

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

**已有缓存或准备就绪后运行。** 以下用 Bash，在已经断网的机器或无网络的容器中执行，当前目录为独立测试检出的 `work/gpt4scene_smoke/`。先设置 `ARCHIVE_SMOKE` 指向存有三项资源的本地原项目同名目录，`TEST_PYTHON` 指向准备好的解释器，例如原项目下的 `results/gpt4o_v1/deps/venv/bin/python`。若已在测试检出中预置资源，可设置好 `TEST_PYTHON` 后从校验哈希处开始。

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

保持配置文件禁读时，预期有以下 4 项失败，命令会保留非零退出状态。

| 测试文件 | 用例 |
| --- | --- |
| `test_smoke.py` | `test_default_config_prefers_local_and_falls_back_to_env` |
| `test_smoke.py` | `test_config_values_are_literal_and_environment_overrides_file` |
| `test_smoke.py` | `test_dry_run_uses_default_config_without_network_or_key` |
| `test_objlist_v1_finalize.py` | `test_candidates_allow_only_new_code_and_results_excluding_sensitive_caches` |

前三项需要读回自行创建的临时配置，第四项在清理名为 `.env` 的临时目录时命中读取保护。上次最初缺评分资源时出现的 3 个 pycocoevalcap 失败、4 个官方评分文件初始化错误、1 个 skimage 模块收集错误，在补齐资源后均消失。
