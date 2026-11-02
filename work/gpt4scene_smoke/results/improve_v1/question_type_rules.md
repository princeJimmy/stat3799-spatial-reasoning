# 新题型规则

函数improve_v1_rules.classify先去掉数据附带的答案指令，规范化Unicode/空白/what’s缩写。明确what/which color/colour、what is/are the color(s)归颜色；how many归计数；where及what/which引导的location/position/direction/side/room/area/part/corner/section/level问句归位置（允许in/on/at/to/from前置）。其他what/which仍为其他what/which，其余为其他问句。

保守区分：What is on the wall?、What is located beside the door?、Which chair is blue?询问物体身份，不是位置或颜色本身；What is the location of the chair?、On what part ... located?询问位置。规则不读取答案、模型输出或测试指标。单元测试覆盖上述边界。

S1仅去显式<OBJ###>/object ID N/obj N、Frame N标记，及非计数题的纯阿拉伯数字；不擅自删除短语中普通数字（如room3），不把英文数字词视为物体ID，不利用参考答案。
