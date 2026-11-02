# 官方离线评分检查

原环境有Java21.0.3、PyTorch、NumPy和SciPy，缺`pycocoevalcap`、`omegaconf`、`easydict`。因此原封不动直接启动`evaluate/calculate_scores.py`的配置CLI不可用。

本次仅把`pycocoevalcap==1.2`装入`results/baseline_v1/deps/`，没有修改系统包或上游文件。直接导入原始`utils.eval.calc_scanqa_score`并传入预测列表及官方PTB/BLEU/METEOR/ROUGE/CIDEr scorer，可以离线评分ScanQA，无需加载3D属性文件或模型。

METEOR1.5默认资源路径在含中文/空格目录下被Java二次URL编码，首次检查报`file not found`，详见`offline_scoring_check.json`。新文件`baseline_v1_score.py::LocalMeteor`只在启动参数中显式给出同一`paraphrase-en.gz`的`-a`路径；JAR、词表、匹配模块、参数和上游评分函数均未改。`offline_scoring_verified.json`记录了两条离线样例成功返回全套指标的结果，不是模型实验结果。

正式评分保留上游的细节：清理预测后匹配未经再次清理的参考答案；refined EM采用去空格的双向子串匹配，不能当作人工语义正确率。另行报告原`run.score_answer`严格规范化EM和计数v2，两者口径不同。论文百分制参考数值对应本地指标×100。
