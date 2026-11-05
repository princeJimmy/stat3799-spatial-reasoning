# sparse_v1 预注册

登记日期为2026年11月5日（香港时间）。本文件和SHA256先于任何sparse_v1模型请求提交并推送至main。登记后修改另写AMENDMENT.md。

## 数据与图像

使用factors_v1和gpt4o_v1相同的500道ScanQA测试题、47个场景。提示与冻结的M_N_4逐字相同，图像为run.select_frames均匀选择的同4帧，无BEV。选物体和推理只读取问题文本、标记图像和Mask3D预测，不读取ScanQA的obj_id或ref_captions。

新条件为S5_4和Q5_4，每个模型各500题。S5在4帧已识别编号中按出现帧数降序、原始Mask3D框体积降序、编号升序排序，去掉ceiling/floor/wall后取最多5个。Q5先按spatial_scoring.singular处理问题和类别的单复数，类别全称或最后一个词以完整词匹配问题，再按相同规则取最多5个。没有匹配时不补编号。同场景S5共用图像。

原分辨率用marker_removal.remove生成底图，按半径r+4的圆形掩码贴回应保留单圆点，再按P的RGB、NEAREST、长边512、JPEG质量95流程生成输入。去编号空集必须与已有U_N_4字节一致。重叠簇全部移除，不做OCR。排序只用可识别单圆点。

OCR模板只来自开发集手工选样。900个测试单圆点的未知比例门槛为3%，38个重叠簇单列，按用户澄清不计入门槛分母。种子0抽取120个单圆点供助手逐个目视核对，准确率门槛98%。所有质控和改进版本保留，见ocr_qa和render_qa报告。

## 模型与对照

主模型为gpt-4o-2024-08-06，temperature=0、top_p=1、max_tokens=256、seed=0、图像detail=high。重复验证模型为qwen3-vl-plus，temperature=0、top_p=1、enable_thinking=false、max_tokens=256。并发4，按题相邻交替发送S5和Q5，后台nohup加caffeinate运行。

对照不重跑。GPT-4o沿用gpt4o_v1的M_N_4和U_N_4，Qwen沿用factors_v1的M_N_4和U_N_4。新旧条件逐题配对。对照来自不同日期，GPT-4o的system_fingerprint可能改变，保留实际返回并报告。

## 假设与评分

每个模型分别检验H1（S5−U）、H2（S5−M）、H3（Q5−U）、H4（Q5−M）。主要指标为严格EM，使用原run.score_answer、1000次逐题配对bootstrap（种子0）和双侧精确McNemar检验。各模型四个主检验分别做Holm校正，双侧α=0.05。

预注册次要指标CIDEr、ROUGE-L逐项报告配对差和95% bootstrap区间，按题重采样，CIDEr在每次抽样重新计算语料级IDF。次要指标用题内交换条件标签的1000次随机化检验（种子0，双侧，p=(1+不小于观测绝对差的次数)/1001），并对每模型每指标的四个检验分别做Holm校正，区别于主要指标。交换检验的参考语料固定，因此CIDEr每题贡献可以在相同IDF下预计算。探索性分析只在Q5存在匹配的题目子集重复比较。

transport_failure从涉及其条件的配对比较中排除并写入exclusions.json。失败和中断的全部原始记录保留。

## 试跑与运行顺序

正式测试前从开发集选5道题，每模型各跑S5/Q5两条件，共20格试跑。检查完整短答案、输入token，并用GPT-4o每条件试跑平均usage费用乘以500外推1000格成本。若外推超过4美元则停止并报告，不进入正式测试。

测试先完成GPT-4o的S5/Q5一对，再跑Qwen。每模型完成时保存checkpoint并提交结果。

本次累计预算上限分别为GPT-4o4.50美元和Qwen5元人民币，均包括试跑和重试。发出前保留在途费用上界。GPT-4o按输入2.50、输出10.00美元每百万token计价，Qwen沿用factors_v1的输入1、输出10元每百万token计价。费用到达上限则停止派发并保留记录。
