# 运行与核验记录

日期：2026-11-10（Asia/Hong_Kong）。模型API调用0次，费用¥0。

## 时间顺序与冻结

- 规则先写入PLAN.md，SHA256：`6c18633cb82f818c6e63b842ddb01e5a83937ee533ca72f84a9161e5f1bfda5b`。
- 单元测试通过后，规则、代码、测试及输入哈希以提交`dcef80f7680a5949efbc68fa278ada71e1ab9ab7`先推送到main，随后才计算工具答案。
- 工具阶段没有解析参考值或模型结果；570行tool_answers.json先锁定SHA256：`e697adad832d558398681c05724c60f439a2d29996171dc746d5f77e5c5be857`，然后才调用评分阶段。
- 参考列只从pruned分片投影获准570题；复用v1的ID隔离函数，在参考列读取之前先验证该分片不含493个隔离ID。模型结果只来自vsi_objlist_v1中相同570题的q3_R_G32/q36_R_G32。

## 测试和独立核查

- 39项相关pytest通过：17项v2测试、18项v1纯函数/合成数据测试、4项官方评分源码一致性测试。未执行读取确证题结果的旧分析程序。
- 用独立邻接表及DFS核对274个候选图、430个合并分量的成员和包围边界，全部一致。
- 核对464条回退记录的原答案和零差值，以及16组混合增益恒等式，全部一致。464条是各任务/合并任务、版本及模型报表中的记录数，不是独立题数。
- 独立核查未读取参考答案、未重算得分，记录见independent_audit.json。
- Git对象清单与工作区diff均确认metric_tool_check_v1代码、测试、声明、结论及全部结果未改变；没有打开v1逐题scores.json。
- 冻结源文件与全部结果哈希校验通过。

## 异常与访问限制

- 无计算或测试失败，没有修改冻结规则或代码、没有事后调参重算，未产生AMENDMENT。
- PyArrow的CPU缓存/NEON探测被macOS沙箱拒绝，打印sysctlbyname警告；数据读取和评分成功，原提示保留在score.log。
- 文献的CVPR PDF访问403，转用arXiv原文。公开检索结果自动附带示例答案及论文结果表，未映射其本地ID、未用于匹配规则，无法保证这些公开示例与保留题完全无重叠。没有打开本地vsi_v1参考答案或模型结果文件。详见冻结前的SOURCE_REVIEW_NOTE.md。
- 因为存在上述公开检索附带信息，报告只作开发集分析，不宣称具有完全未见确证信息的实验隔离。后续确证应保留这一访问记录。

## 复现命令

在work/gpt4scene_smoke目录执行，使用现有依赖环境；已有结果通过哈希验证后复用，不覆盖重算。

```sh
results/gpt4o_v1/deps/venv/bin/python -B -m pytest -q -p no:cacheprovider test_metric_tool_check_v2.py test_metric_tool_check_v1.py test_vsi_v1_scoring.py
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v2.py freeze
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v2.py build
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v2.py score
results/gpt4o_v1/deps/venv/bin/python -B metric_tool_check_v2.py validate
```
