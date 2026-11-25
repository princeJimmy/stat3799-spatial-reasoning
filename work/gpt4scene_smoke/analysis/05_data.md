# 数据与覆盖补充核查

本文件补充原始请求中的数据盘点。没有访问新数据源、下载训练集或加载未知pickle文件。

| 数据 | 本地规模 | split | 来源/用途 |
| --- | --- | --- | --- |
| scanqa_val.json | 4675题，71场景 | val | 作者GPT4Scene-Val-Annotation；问答参考 |
| sqa3d_val.json | 3261题，65场景 | val | 同上；未运行 |
| selected_images_mark_3D_val_32.json | 143场景，逐场景1BEV+32帧路径 | val | 作者预处理图像索引，不是已下载图像总量 |
| 本地JPEG | 184原始帧、3BEV | val子集 | 标记已存在于作者JPEG；本地拼图另存results |
| 训练/微调数据 | 未知（未发现本项目实际训练数据） | 未知 | 上游README/脚本链接不等于本地已训练 |

## 已运行集之间的重叠

| 实验对 | 同scene/qid交集 | 场景交集 |
| --- | --- | --- |
| paired10 / count_diagnostic12 | 3 | 3 |
| paired10 / keyframe20 | 0 | 0 |
| keyframe20 / evidence_integration20 | 0 | 0 |
| paired10 / evidence_integration20 | 0 | 0 |

count_diagnostic复用最初3道失败题，是开发诊断集；新keyframe排除3个旧场景，新evidence排除全部13个旧场景。后者的20题随后又被modification_acceptance用于已知结果的开发回放，不产生新的独立测试集。

## 文本重复检查的可用范围

训练数据未在本地发现，**训练—验证精确重复和高相似题重叠均未知**，无法从零训练文件推断没有污染；API预训练数据也未知。以下只检查本地验证集自身，不是训练泄漏结论。同一句问题在不同场景可以是合法不同问题。规范化仅NFKC/casefold/边缘标点/空白/冠词/0–20数字词，不做语义近似。

| 数据 | 原文重复组/额外行 | 规范化重复组/额外行 |
| --- | --- | --- |
| ScanQA val | {'duplicate_groups': 205, 'extra_rows': 369} | {'duplicate_groups': 206, 'extra_rows': 370} |
| SQA3D val | {'duplicate_groups': 1, 'extra_rows': 1} | {'duplicate_groups': 1, 'extra_rows': 1} |

上游训练数据源为README中的alexzyqi/GPT4Scene-All/ScanAlign，精确训练条数、训练split文件和权重训练过程未知。本地无ScanRefer/Multi3DRefer/Scan2Cap标注或预测可用性证据；上游配置指向annotation目录并不证明已下载。预测实例3D属性已存在于metadata核查目录，312场景是属性文件规模，不是已评测场景数。
