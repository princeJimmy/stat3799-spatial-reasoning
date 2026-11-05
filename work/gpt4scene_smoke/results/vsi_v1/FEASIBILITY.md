# vsi_v1 可行性核对

核对日期：2026-11-05。模型调用数为 0，模型费用为 ¥0。

使用官方 debiased 配置，数据版本 `3a6a1cf9ac54c403509b15260897cc6ddc41b408`。标注共 2,362 行，其中 ScanNet 935 题、86 场景；ScanNet 不少于400题，未改用 full。
输入全部核验并在本地可用：493 题、46 场景。八类任务中 7 类不少于30题。A段门槛：**通过**。

| 任务 | ScanNet 全部 | 输入覆盖 |
|---|---:|---:|
| object_counting | 93 | 50 |
| object_abs_distance | 182 | 86 |
| object_size_estimation | 146 | 70 |
| room_size_estimation | 61 | 31 |
| object_rel_distance | 106 | 48 |
| object_rel_direction | 126 | 69 |
| route_planning | 41 | 26 |
| obj_appearance_order | 180 | 113 |

相对方向的 easy/medium/hard 合并为一类；原始子类计数保存在 coverage.json。

需用 1518 张文件（每场景32帧及1张BEV）。文件清单、原始尺寸、CRC和SHA256见 asset_manifest.json；数据仓库版本、parquet/选帧清单/Mask3D文件的SHA256见 source_manifest.json。
公开 GPT4Scene-Val-Dataset 地址返回 HTTP 401，改用用户指定的公开 GPT4Scene-All；ZIP目录在固定版本重新读取并核对，未下载完整ZIP或VSI视频。

缺失场景按完整扫描ID核对，未将 _01/_02 等扫描替换为同一房间的 _00。缺失项如下：

| 场景 | 题数 | 原因 |
|---|---:|---|
| scene0025_01 | 18 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0030_02 | 13 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0046_01 | 18 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0050_01 | 14 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0077_01 | 3 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0081_02 | 3 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0086_02 | 8 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0088_01 | 3 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0095_01 | 5 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0146_01 | 6 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0164_02 | 19 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0169_01 | 7 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0193_01 | 7 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0203_01 | 4 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0207_02 | 32 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0221_01 | 16 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0222_01 | 20 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0277_02 | 9 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0307_02 | 12 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0357_01 | 17 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0378_01 | 16 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0435_02 | 20 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0474_04 | 9 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0488_01 | 4 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0568_02 | 14 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0574_01 | 4 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0575_01 | 10 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0580_01 | 24 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0591_01 | 18 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0616_01 | 4 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0629_01 | 8 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0651_02 | 15 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0664_02 | 5 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0671_01 | 3 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0684_01 | 5 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0696_01 | 12 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0697_01 | 21 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0700_02 | 9 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0702_02 | 4 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |
| scene0704_01 | 3 | marked_frame_directory_missing, official_32_frame_selection_missing, bev_missing |

若继续，选入493题，其中10题留作试跑、483题正式测试；10条件共4930个首轮调用（100试跑＋4830正式）。
依据历史512像素图约194视觉token/张、每请求预留200文本token及16输出token，估算约¥14.686；按250视觉token/张、1500文本token及256输出token保守估算约¥36.655。两者均不含额外重试，实际试跑后重估；本轮含重试预算上限¥40。
单价沿用 factors_v1：输入¥1/百万token，输出¥10/百万token。它是按注册单价的用量估价，不是服务商账单。

数据版本说明：该 debiased 集是官方保留的人工设计去偏子集，非自动IBP输出。只做同版本内部配对比较。
覆盖仅证明场景ID及公开输入文件匹配；本任务未下载VSI视频，因此没有逐帧核对两个项目的视频转换过程。

[VSI-Bench 数据卡](https://huggingface.co/datasets/nyu-visionx/VSI-Bench/blob/3a6a1cf9ac54c403509b15260897cc6ddc41b408/README.md)；[官方评分代码](https://github.com/vision-x-nyu/thinking-in-space/blob/51e089c3ae69b9435e9489058610f5b3964c56a8/lmms_eval/tasks/vsibench/utils.py)。
