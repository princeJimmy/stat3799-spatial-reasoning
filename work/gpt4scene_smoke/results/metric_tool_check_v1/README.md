# metric_tool_check_v1

结论：**Mask3D 度量不足以支撑该路线**。零模型API调用，费用¥0。
只分析已声明为开发集的vsi_v2正式570题；未读取vsi_v1保留题参考答案。得分0–100，差值为分。

## 预先固定的判定标准

- 距离：主版本覆盖率≥50%，且工具MRA比q36_R_G32高≥10分。
- 尺寸：主版本覆盖率≥50%，且工具MRA比q36_R_G32高≥5分。
- 面积仅14题，仅描述；宽松版本不参与主判定。两项均不通过时结论为“Mask3D 度量不足以支撑该路线”，不调整规则重算。
- 阈值使用未四舍五入点估计；每项bootstrap 1000次、seed=0。详见PLAN.md及冻结哈希。

## A. 工具度量

| 任务 | 版本 | 覆盖/总题 | 覆盖率% | 工具MRA | q3原图MRA | q36原图MRA |
|---|---|---:|---:|---:|---:|---:|
| object_abs_distance | strict | 16/83 | 19.28 | 83.75 | 48.75 | 55.62 |
| object_abs_distance | relaxed | 60/83 | 72.29 | 52.83 | 55.50 | 51.83 |
| object_abs_distance | relaxed_multi_only | 44/83 | 53.01 | 41.59 | 57.95 | 50.45 |
| object_size_estimation | strict | 38/108 | 35.19 | 92.37 | 84.21 | 82.11 |
| object_size_estimation | relaxed | 92/108 | 85.19 | 75.65 | 76.20 | 76.20 |
| object_size_estimation | relaxed_multi_only | 54/108 | 50.00 | 63.89 | 70.56 | 72.04 |
| room_size_estimation | floor_box | 0/14 | 0.00 | NA | NA | NA |
| room_size_estimation | object_hull | 14/14 | 100.00 | 73.57 | 40.71 | 47.86 |

strict为主版本；relaxed是宽松版本全部覆盖题；relaxed_multi_only仅含多实例且宽松可计算的题。各行模型与工具使用同一批题。

| 任务 | 版本 | 对照 | 配对差值 | 按题95% CI | 按场景聚类95% CI |
|---|---|---|---:|---|---|
| object_abs_distance | strict | q3_R_G32 | 35.00 | [11.86, 56.88] | [11.67, 65.62] |
| object_abs_distance | strict | q36_R_G32 | 28.12 | [10.00, 48.12] | [12.00, 40.72] |
| object_abs_distance | relaxed | q3_R_G32 | -2.67 | [-17.17, 11.67] | [-20.00, 13.05] |
| object_abs_distance | relaxed | q36_R_G32 | 1.00 | [-11.50, 15.17] | [-13.96, 14.35] |
| object_abs_distance | relaxed_multi_only | q3_R_G32 | -16.36 | [-32.95, 0.02] | [-31.48, -1.79] |
| object_abs_distance | relaxed_multi_only | q36_R_G32 | -8.86 | [-23.86, 7.27] | [-22.82, 5.48] |
| object_size_estimation | strict | q3_R_G32 | 8.16 | [0.79, 16.32] | [-0.01, 16.11] |
| object_size_estimation | strict | q36_R_G32 | 10.26 | [2.63, 17.90] | [4.06, 15.42] |
| object_size_estimation | relaxed | q3_R_G32 | -0.54 | [-7.39, 6.31] | [-8.75, 7.21] |
| object_size_estimation | relaxed | q36_R_G32 | -0.54 | [-7.83, 6.63] | [-8.26, 6.57] |
| object_size_estimation | relaxed_multi_only | q3_R_G32 | -6.67 | [-17.41, 3.89] | [-18.60, 5.25] |
| object_size_estimation | relaxed_multi_only | q36_R_G32 | -8.15 | [-19.08, 2.59] | [-18.98, 4.12] |
| room_size_estimation | floor_box | q3_R_G32 | NA | NA | NA |
| room_size_estimation | floor_box | q36_R_G32 | NA | NA | NA |
| room_size_estimation | object_hull | q3_R_G32 | 32.86 | [13.57, 49.30] | [15.00, 52.14] |
| room_size_estimation | object_hull | q36_R_G32 | 25.71 | [9.29, 43.59] | [8.57, 44.30] |

| 任务 | 多实例题 | 至少一类无精确匹配 | 模板不支持 | 判定 |
|---|---:|---:|---:|---|
| object_abs_distance | 59 | 23 | 0 | 不通过 |
| object_size_estimation | 54 | 16 | 0 | 不通过 |
| room_size_estimation | 0 | 0 | 0 | 仅描述 |

45个场景无标签精确为floor的预测实例；floor_box未覆盖，未以shower floor代替。凸包使用已清洗清单中所有物体框的投影角点。

## B. 模型误差方向

log为自然对数；只对预测和真值均正的题计算，不加epsilon。高低估使用所有有限数值预测。

| 任务 | 模型 | 总题/有效log | log中位数 | Q1 | Q3 | IQR | 高估 | 低估 | 相等 | 无效预测 | 零预测 | 负预测 | 非正真值 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| object_abs_distance | q3_R_G32 | 83/83 | -0.21 | -0.52 | 0.04 | 0.56 | 22 | 53 | 8 | 0 | 0 | 0 | 0 |
| object_abs_distance | q36_R_G32 | 83/82 | 0.09 | -0.16 | 0.35 | 0.51 | 48 | 28 | 6 | 1 | 0 | 0 | 0 |
| object_size_estimation | q3_R_G32 | 108/108 | -0.07 | -0.22 | 0.01 | 0.23 | 30 | 76 | 2 | 0 | 0 | 0 | 0 |
| object_size_estimation | q36_R_G32 | 108/108 | -0.03 | -0.13 | 0.07 | 0.21 | 45 | 59 | 4 | 0 | 0 | 0 | 0 |
| room_size_estimation | q3_R_G32 | 14/14 | 0.29 | 0.17 | 0.41 | 0.24 | 12 | 2 | 0 | 0 | 0 | 0 | 0 |
| room_size_estimation | q36_R_G32 | 14/14 | 0.23 | 0.10 | 0.37 | 0.27 | 11 | 3 | 0 | 0 | 0 | 0 | 0 |
| object_counting | q3_R_G32 | 60/60 | 0.00 | 0.00 | 0.41 | 0.41 | 19 | 2 | 39 | 0 | 0 | 0 | 0 |
| object_counting | q36_R_G32 | 60/60 | 0.00 | 0.00 | 0.00 | 0.00 | 9 | 3 | 48 | 0 | 0 | 0 | 0 |

## C. q36图加清单答案的接近程度

距离主版本的公共可比较子集n=15。相对工具答案的误差中位数为20.00%；相对q36原图答案为4.35%。
逐题更接近工具/原图/并列：4/11/0。排除原因：{"tool_not_covered": 67, "baseline_invalid_or_nonpositive": 1}。
这只能描述答案更接近哪一方，不能单独确认模型内部是否忽略了清单。清单提示中的坐标显示为一位小数，而本工具按输入JSON保存的两位数值计算。

## 限制与复现

精确类别匹配、实例歧义、预测误检漏检、AABB形状与坐标误差均影响覆盖和度量；凸包不是墙体定义的房间面积。未用参考答案挑选实例。宽松最小距离可能被重叠或错误匹配拉到0。
按场景聚类CI仅反映本批覆盖场景内的不确定性；570题是开发集，结果不能作为新场景确证。
tool_answers.json在参考读取前冻结；scores.json含逐题配对分数与C的逐题接近值，不包含参考答案副本。输入和代码SHA256见freeze.json；运行事件、测试日志与隔离检查均保留。
命令：python -m unittest test_metric_tool_check_v1；python metric_tool_check_v1.py freeze；build；score；validate。已存在输出通过哈希校验后复用，不覆盖重算。
