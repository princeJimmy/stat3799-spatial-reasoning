# 输入图像与missing_view核查

本次审计直接目视检查全部23个场景的8帧拼图，以及最初3场景的拼图+BEV预览；另看scene0030_00的0.jpg与1426.jpg完整原图。图像完整性/路径检查由audit.py完成。没有新增VLM调用，也没有运行预测分割或创建新真值。

这是助手图像检查，不是人工完成标注。它能发现“输入中明显存在相关候选”的反例，不能证明已覆盖全场景全部物体；BEV重建缺口、遮挡、目标歧义也不能随意视为不存在。计数答案与参考不符不自动说明missing_view；同样UNKNOWN、not_seen和C输入中某原图被裁切，都不证明相关物体在整个拼图里不存在。

**没有一条错误被确认为missing_view。该类别真实错误数量为未知，不能把0条已确认解释成缺视角发生率0%。** 每条错误都保留实际输入图像和原始8帧路径，便于复核。所有100条样本的missing_view字段均保留未知；不存在把模型的解释直接写成覆盖真值的情况。

| 场景 | 已目视图像（相对实验根目录） | BEV | 观察与限制 | missing_view结论 |
| --- | --- | --- | --- | --- |
| scene0011_00 | results/scanqa_scene0011_00_q0/preview.jpg | 已检查，只有paired10 B实际使用 | 厨房椅子、桌子在0/1657/2033/2335等帧及BEV可见；左右范围与ID对应仍需解释，不能归因于完全没有椅子视角。 | 未知，未确认缺失 |
| scene0251_00 | results/paired10/scenes/scene0251_00/preview.jpg | 已检查，只有paired10 B实际使用 | 椅子/桌子在880与1076可见；3、4号及重复视角存在，BEV也含候选。是否跨帧重复计数未知。 | 未知，未确认缺失 |
| scene0353_00 | results/paired10/scenes/scene0353_00/preview.jpg | 已检查，只有paired10 B实际使用 | 2081、2554、2932含座椅/遮挡候选，BEV也有杂乱实例；编号归属与候选成员资格未获得人工完成参照。 | 未知，未确认缺失 |
| scene0377_00 | results/keyframe20/assets/scene0377_00/frames_256.jpg | 该实验未输入BEV | 372/515等有窗口、墙上架子候选，非完全无架子视角；left-of关系范围未知。 | 未知，未确认缺失 |
| scene0357_00 | results/keyframe20/assets/scene0357_00/frames_256.jpg | 该实验未输入BEV | 0/115/894见柜门和鞋候选；遮挡和pair计数单位不能由拼图直接裁定。 | 未知，未确认缺失 |
| scene0378_00 | results/keyframe20/assets/scene0378_00/frames_256.jpg | 该实验未输入BEV | 1080/1320/1620见书架、1080见文件柜；层板/架子单位含糊，参考数量有分歧。 | 未知，未确认缺失 |
| scene0256_00 | results/keyframe20/assets/scene0256_00/frames_256.jpg | 该实验未输入BEV | 桌支架与盒子在0/444/641/888等视图可见；“每侧”与整体计数语义不可由数字匹配认证。 | 未知，未确认缺失 |
| scene0300_00 | results/keyframe20/assets/scene0300_00/frames_256.jpg | 该实验未输入BEV | 椅子与书架在0/498/1219/1496等视图可见；旧EM对2 bookshelves存在格式影响。 | 未知，未确认缺失 |
| scene0329_00 | results/keyframe20/assets/scene0329_00/frames_256.jpg | 该实验未输入BEV | 1533可见照片集合和白板，890含墙面线索；小图清晰度及单张照片/纸页单位未知，不判missing_view。 | 未知，未确认缺失 |
| scene0314_00 | results/keyframe20/assets/scene0314_00/frames_256.jpg | 该实验未输入BEV | 桌上显示器及办公椅在多帧出现；椅腿有遮挡，不能证明全量腿数或正确目标。 | 未知，未确认缺失 |
| scene0025_00 | results/keyframe20/assets/scene0025_00/frames_256.jpg | 该实验未输入BEV | 0/1357/1913有桌后瓶状小物与显示器候选；瓶子细节需原图，不能将A=0当作缺失视角证明。 | 未知，未确认缺失 |
| scene0015_00 | results/keyframe20/assets/scene0015_00/frames_256.jpg | 该实验未输入BEV | 多视角可见桌椅，目标桌、Starbucks杯和朝向关系存在定位歧义；不属于完全无椅子图像。 | 未知，未确认缺失 |
| scene0423_00 | results/keyframe20/assets/scene0423_00/frames_256.jpg | 该实验未输入BEV | 0/219/316/438/536/658/755可见多把白色椅子与圆桌；单张裁切不等于拼图中该对象不存在。 | 未知，未确认缺失 |
| scene0095_00 | results/evidence_integration20/assets/scene0095_00/frames_256.jpg | 该实验未输入BEV | 0/472/1155/1417含iMac和椅子候选；白柜在1627附近，完整成员资格与参考6/10冲突未裁决。 | 未知，未确认缺失 |
| scene0050_00 | results/evidence_integration20/assets/scene0050_00/frames_256.jpg | 该实验未输入BEV | 0/590左侧见堆叠盒状候选；题目指定stool及desk/laptop未可靠定位。缺视角、术语或标注问题均无法确定。 | 未知，未确认缺失 |
| scene0144_00 | results/evidence_integration20/assets/scene0144_00/frames_256.jpg | 该实验未输入BEV | 桌椅与窗口/窗帘候选在0/182/820/1002/1413可见；C=0并不能证明窗帘没输入。 | 未知，未确认缺失 |
| scene0046_00 | results/evidence_integration20/assets/scene0046_00/frames_256.jpg | 该实验未输入BEV | 708/1023有地面鞋候选，多帧见扶手椅；遮挡的椅腿/鞋对数不据小图认证。 | 未知，未确认缺失 |
| scene0354_00 | results/evidence_integration20/assets/scene0354_00/frames_256.jpg | 该实验未输入BEV | 多帧可见黑/红办公椅和高处电视；红backside类别与above关系的成员数未知。 | 未知，未确认缺失 |
| scene0030_00 | results/evidence_integration20/assets/scene0030_00/frames_256.jpg | 该实验未输入BEV | 0、1426及其他帧见相邻墙上的绿色板面；另看0/1426原图有白墙/转角分隔线索，不能凭共享86号认定一块板。 | 未知，未确认缺失 |
| scene0343_00 | results/evidence_integration20/assets/scene0343_00/frames_256.jpg | 该实验未输入BEV | 0/352/508/704/860可见多张木桌、层板/抽屉候选；目标桌和计数单位未人工确定。 | 未知，未确认缺失 |
| scene0222_00 | results/evidence_integration20/assets/scene0222_00/frames_256.jpg | 该实验未输入BEV | 1548附近冰箱和多个垃圾桶候选可见；床/桌关系部分裁切，无法确认全范围是否覆盖。 | 未知，未确认缺失 |
| scene0412_00 | results/evidence_integration20/assets/scene0412_00/frames_256.jpg | 该实验未输入BEV | 300/975/2326可见绿盖垃圾桶、盖孔候选；小图模糊、床/柜参照不确定，UNKNOWN不证明对象缺失。 | 未知，未确认缺失 |
| scene0207_00 | results/evidence_integration20/assets/scene0207_00/frames_256.jpg | 该实验未输入BEV | 567/1387等可见白色储物架候选，但cabinet sections及shelf levels的精确目标/数量未确认。 | 未知，未确认缺失 |

## 独立对象证据的限制

object_verify15中12个指定ID观察和3次扫描的图像是上述最初3场景的单帧原图。既存两份助手盲核及metadata_findings记录ID26/ID2的绑定风险、ID23投影重叠等，人工复核完成记录为0。未把这些暂定标记绑定问题提升为新的人工真值，也未将单帧中ID缺失等同全场景对象缺失。原始推理帧与BEV没有被重画或更改。
