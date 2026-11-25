# 2026-11-02：完整基线与开发/测试实验

模型为北京地域`qwen3-vl-plus`，temperature=0、top_p=1、enable_thinking=False、max_tokens=256。未做本地训练或三维重建。

## 基线

在冻结的ScanQA val 500题、47个场景上比较A（8帧256格拼图，无BEV）与P（32帧最长边512、BEV、33张独立图片），另对A的100题子集独立重复一次。

|配置|n|严格EM|95%题级bootstrap CI|
|---|---:|---:|---:|
|A|500|22.2%|18.6%–26.0%|
|P|500|25.8%|22.2%–29.8%|

P−A为3.6个百分点，配对95%CI为0.4至7.0，McNemar p=0.03558。A重复子集有5/100题规范化答案变化，EM由20%变为21%。

- [完整基线汇总](work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/README.md)
- [完整基线报告](work/gpt4scene_smoke/results/baseline_v1/resume_20261102_01/final/report.md)
- [基线完成记录](work/gpt4scene_smoke/results/baseline_v1/COMPLETED_20261102.md)

`baseline_v1/`根目录的旧README/report保留充值前的中断快照；完整结论以以上`final/`文件为准。历史失败及中断记录没有删除。

## 开发与冻结测试

开发集为原23个开发场景中未用过的200题，与500题测试集无场景交叉。Few-shot来自ScanQA官方训练集，每个新题型候选20条，基础配置每类2条，共10条纯文本格式示例。新题型规则及单元测试均随代码上传。

|开发条件|严格EM|
|---|---:|
|P0 / S1后处理|30.0% / 30.0%|
|S2原始 / 后处理|33.5% / 33.5%|
|S3原始 / 后处理|32.5% / 32.5%|
|去BEV|31.5%|
|16帧＋BEV|33.5%|
|8帧＋BEV|30.0%|
|最长边384|29.5%|

按预先登记的开发选择规则冻结S2＋S1后处理。未触发额外调整轮次。只在500题测试集运行该方案一次：严格EM为27.0%，相对原P增加1.2个百分点，配对95%CI为−1.2至3.6，McNemar p=0.4296，区间包含0。refined EM为44.6%→43.8%，p=0.7122。

- [一页汇总](work/gpt4scene_smoke/results/improve_v1/README.md)
- [完整报告](work/gpt4scene_smoke/results/improve_v1/report.md)
- [开发日志与选择理由](work/gpt4scene_smoke/results/improve_v1/dev_log.md)
- [测试指标CSV](work/gpt4scene_smoke/results/improve_v1/test_metrics.csv)
- [配对差与置信区间](work/gpt4scene_smoke/results/improve_v1/test_paired_metric_deltas.csv)
- [错变对/对变错各10例](work/gpt4scene_smoke/results/improve_v1/test_flip_examples.md)
- [官方计数评分口径说明](work/gpt4scene_smoke/results/improve_v1/metric_notes.md)
- [独立完整性核验](work/gpt4scene_smoke/results/improve_v1/independent_validation.json)

本轮1900个计划单元全部取得有效响应，25次链路失败尝试单独保存，不计为模型答错。基线与改进实验的已知usage标价分别约¥3.6175和¥10.3354；真实账户扣费及无usage失败请求的账单未知。

## 上传范围与读取方式

本次追加源代码、审计、冻结清单、请求文本/图像路径、原始响应、评分、token/延迟/状态记录及统计报告，文件清单和SHA-256见[NOVEMBER_2026_MANIFEST.json](NOVEMBER_2026_MANIFEST.json)。10月31日的备份、文献源码和历史实验保持原样。

真实`.env`、API密钥、账户截图不上传。11月新增的原始/缩放图像、第三方依赖、训练集完整下载及下载缓存未重复放入Git；图像来源和哈希仍在各实验的输入清单及请求记录中。`metadata/train_source.json`记录官方训练标注下载来源，few-shot候选池和实际使用示例单独保留。

历史记录保留生成时的绝对路径和原始哈希，GitHub不能直接打开原电脑的图像路径。图片可按作者公开索引重新取得；原论文模板图作为报告素材保留。历史校验文件说明当时完整工作区的状态，不代表所有被哈希的图片和依赖都已上传。

离线查看CSV/JSON/Markdown不需要API密钥。分类与后处理单元测试：

```bash
cd work/gpt4scene_smoke
python3 -B -m unittest test_improve_v1_rules
```

本地已用版本记录在[requirements-experiments.txt](requirements-experiments.txt)。官方评分还使用Java 21.0.3和pycocoevalcap 1.2；评分脚本按各实验目录的`deps/`加载相关JAR。已有冻结目录不可直接当作新的输出目录重跑，重新实验应使用新的研究版本和独立输出位置。
