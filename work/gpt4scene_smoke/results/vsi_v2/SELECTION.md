# vsi_v2 选题

固定版本 3a6a1cf9ac54c403509b15260897cc6ddc41b408；full共5130个唯一id。官方列名是id，本实验的idx是该id的别名，不使用行号。
排除vsi_v1全部493题后，原46场景池内有580道新题、45个场景。
新题中属于debiased的题数：0；因此D4子集为空时报告不适用，不补题。
不超过600，全部纳入；按seed1留出10题试跑，正式570题。两者互斥，均与vsi_v1全部试跑和正式题无重叠。
场景和 vsi_v1 相同，只是题目不同：此处表示来自同一场景池，不是新场景重复。实际有新题的场景数单列，未人为补足46场景。
无新题场景：scene0621_00。正式题涉及45个场景。

| 任务 | 新题候选 | 试跑 | 正式 |
|---|---:|---:|---:|
| object_counting | 61 | 1 | 60 |
| object_abs_distance | 85 | 2 | 83 |
| object_size_estimation | 109 | 1 | 108 |
| room_size_estimation | 15 | 1 | 14 |
| object_rel_distance | 62 | 1 | 61 |
| object_rel_direction | 116 | 2 | 114 |
| route_planning | 12 | 1 | 11 |
| obj_appearance_order | 120 | 1 | 119 |

方向easy/medium/hard在上表合并。抽样只使用题目、选项、场景和任务字段，未读取ground_truth。
新题均来自官方pruned子集，与vsi_v1的debiased题分布不同；同场景和题目互斥均不意味着独立的新场景验证。
