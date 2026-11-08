# vsi_objlist_v1 试跑

60格中解析/链路/截断异常 3 格；门槛不超过5%。不读取参考答案，不计算试跑正确率。
阶段1预计¥22.085676；阶段2预计¥16.412181；含试跑当前预算占用的整轮预计¥39.369882000000004。
试跑预算占用¥0.872025；硬上限¥38。阶段1通过：True；阶段2允许：False。

| 模型/条件 | 有usage格数 | 平均输入token | 平均输出token | 570题估价元 |
|---|---:|---:|---:|---:|
| q3_RL | 10 | 9439.3 | 2.8 | 5.396361 |
| q3_ML | 10 | 9436.3 | 2.8 | 5.394651 |
| q3_TL | 10 | 3219.3 | 3.3 | 1.853811 |
| q36_RL | 10 | 9526.5 | 2.8 | 10.879362 |
| q36_ML | 10 | 9523.5 | 23.5 | 11.01753 |
| q36_TL | 10 | 3306.5 | 27.3 | 3.956142 |

返回model：qwen3-vl-plus, qwen3.6-plus-2026-04-02
估算使用北京标准价：qwen3-vl-plus输入¥1/百万、输出¥10/百万；qwen3.6-plus输入¥2/百万、输出¥12/百万。未假定缓存或免费额度。
阶段估计只使用已知usage均值；试跑未知费用仍完整预留，后续每次重试再次预留。估价不等于控制台实际扣费。
- {"cell_id": "pilot_q36_TL_scene0356_00_4256", "status": "ok", "parse_valid": false, "finish_reason": "length"}
- {"cell_id": "pilot_q36_ML_scene0426_00_3885", "status": "ok", "parse_valid": false, "finish_reason": "stop"}
- {"cell_id": "pilot_q3_TL_scene0658_00_3785", "status": "ok", "parse_valid": false, "finish_reason": "stop"}
