# metric_tool_check_v1

状态：计划已写入，尚未计算工具答案或工具得分。零模型API调用。

预先固定的判定标准：

- object_abs_distance：主版本覆盖率≥50%，且覆盖题上工具MRA比q36_R_G32高≥10分，才通过。
- object_size_estimation：主版本覆盖率≥50%，且覆盖题上工具MRA比q36_R_G32高≥5分，才通过。
- room_size_estimation仅14题，描述性报告，不参与判定。
- 两项都不通过时，结论写“Mask3D 度量不足以支撑该路线”；不调整规则重算。

详细计算、隔离规则及bootstrap规则见PLAN.md，数据用途变更见DEV_SET_DECLARATION.md。
