# 运行记录

日期：2026-11-10（Asia/Hong_Kong）。

- 计算前已提交并推送冻结计划、实现及18项单元测试：`105d474a3`。PLAN的SHA256为`9a50cd36a03dcd9b1ad2ede5daf4a3cc246520e62c22a0af8c4998fba845dbbd`。
- build阶段未读取参考值或模型结果；保存570行工具记录，锁定SHA256为`6fd307dc752db7c66376db669ed066c5893ec35992b055ddf06278593c92d975`，然后才执行score。
- 只从pruned分片投影获准570个ID的参考列。先读ID验证该分片不含vsi_v1全部493个隔离ID；未打开debiased标注文件或使用旧的合并参考加载函数。
- 模型API调用0次，费用¥0；计算命令在阻止socket网络连接的上下文内执行，不读取.env。
- 运行无失败或规则偏离，无AMENDMENT。数据限制：原始预测中45个场景均无精确floor标签；按冻结计划将floor_box记为未覆盖，未更换类别。
- PyArrow打印了macOS沙箱拒绝sysctlbyname查询CPU缓存/NEON信息的提示；读表、计算和测试均成功。原提示保留在freeze.log、score.log和tests_pre_freeze.log，未通过更改数据或计算规则处理。
- 最终相关测试22项通过（18项新测试及4项官方评分一致性测试）。没有执行会读取保留标注的旧分析程序；官方评分测试使用源码定义和合成例子，不读取保留参考答案。
- 独立几何校验全部通过：16道严格距离用上下界公式核对、38道严格尺寸核对、14道凸包面积与SciPy ConvexHull核对。该校验不使用参考答案、不重算得分；详见geometry_audit.json。
- 冻结源文件与结果哈希验证通过；旧实验文件未修改，失败和日志均未删除。

复现命令（在work/gpt4scene_smoke目录，使用已有依赖环境）：

```sh
results/gpt4o_v1/deps/venv/bin/python -B -m pytest -q -p no:cacheprovider test_metric_tool_check_v1.py test_vsi_v1_scoring.py
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v1.py freeze
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v1.py build
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v1.py score
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v1.py validate
```

已有输出会在哈希验证后复用；不会覆盖后重新计算。首次运行的各阶段日志及带时区时间戳的events文件已保留。
