# vsi_v2 预注册：新题重复与原视频基线

本文件在任何本轮模型请求之前提交并推送。提交后不修改；必要变更另写 AMENDMENT.md，保留旧记录。

## 1. 题目与重复范围

- VSI-Bench 官方 full 配置，固定版本 `3a6a1cf9ac54c403509b15260897cc6ddc41b408`，由同版本 test_debiased.parquet 与 test_pruned.parquet 组成。数据SHA256见selection.json和下载回执。
- 仅 ScanNet，来自 vsi_v1 已覆盖的46场景池，排除其全部493道题（483正式、10试跑）。官方字段名为id，本轮idx是该唯一id的别名，不使用行号。
- 得到580道新题，实际45个场景。因不超过600全部使用；seed=1按原始任务标签每类随机留1道、补足10道试跑，余570道正式。列表及SHA在调用前冻结。全部新题均不属于debiased版本，D4空子集不补题。
- 场景和vsi_v1相同，只是题目不同：这是题目层面的重复，不是场景层面的重复；pruned题与旧debiased题的分布也不同。scene0621_00没有新题。
- 选题和推理只使用id、dataset、scene_name、question_type、question、options、pruned及推导的debiased标记；ground_truth仅在全部正式请求终结、核对尝试账本后由评分程序读取。

## 2. 输入与条件

五条件全部无BEV：M_N_32（GPT4Scene带编号32帧）、U_N_32（逐字节复用vsi_v1去编号32帧）、R_G32（原视频对应同样32帧）、R_U32（整段原视频均匀32帧）、T_0（纯文本）。

原视频来自同固定版本scannet.zip，SHA256 `787b0c061bde5c1f5e076012c1239340fdb1330787c644977c7cad5cdbe1d548`。只解压46场景，所有视频和抽帧仅保存在忽略目录。

离线匹配方法在查看匹配结果前冻结于frame_matching_protocol.json：每场景第0/16/31个清单位置为探针，宽320、排除编号区域的RGB SSIM；探针中位数≥0.8确认k对k，否则限于k±60搜索，最优<0.6为未匹配，未匹配>5%停止。实际46/46场景、1472/1472帧均通过同帧号检查，无时间偏移、无需补帧。详细记录见FRAME_MATCH.md和frame_matches/。

R_U32使用 `np.rint(np.linspace(0,N-1,32)).astype(int)`，包含视频首尾。API图像均RGB、PIL NEAREST缩至长边512、JPEG质量95，按视频时间顺序。原视频640×480，GPT4Scene原帧1296×968；缩小后仍可能有清晰度、压缩、纵横比/细节差异。诊断SSIM的居中裁剪只用于相似度计算，不用于API输入。

同一题五条件提示文本逐字相同，直接调用 `vsi_v1_inputs.prompt`：

- 选择题：题目、`Options:`及逐行选项、`Answer with the option's letter from the given choices directly.`
- 数值题：题目、`Please answer the question using a single word or phrase.`
- 共同末句：`Do not answer using an object ID.`

提示不提编号或BEV。`GEN`直接引用vsi_v1：model=qwen3-vl-plus，temperature=0，top_p=1，enable_thinking=False，max_tokens=256。北京端点与vsi_v1一致；不使用GPT-4o，不新增few-shot或选型步骤。

## 3. 评分与确证检验

直接复用vsi_v1_scoring.py，来源官方thinking-in-space提交 `51e089c3ae69b9435e9489058610f5b3964c56a8`。第一token解析、选择字母匹配、官方MRA实现均保持原样，不自行修正官方实现的数值细节。

主要指标为每题0–1得分的逐题平均；选择题正确为1，否则0；数值题使用官方MRA。同时报告官方按任务宏平均（方向子类先各自均值、再等权合并，最后任务间等权）、选择准确率及数值MRA。

三项双侧确证假设共同做Holm校正，alpha=0.05：

| 假设 | 差值 | 含义 |
|---|---|---|
| H1 | M_N_32 − U_N_32 | 重复vsi_v1在32帧下约+6.5分的编号效应 |
| H2 | M_N_32 − R_G32 | 与从未加编号的同视角原视频帧比较 |
| H3 | U_N_32 − R_G32 | 检验去编号修复痕迹及两种图像来源差异 |

直接复用vsi_v1_analysis.inference和compare：按题配对bootstrap 1000次、seed0，百分位95%CI；按题配对符号置换10000次、seed0，双侧p，使用原有加一修正。对H1/H2/H3原始p共同调用原Holm函数。

H3额外做预先固定的配对t TOST：等效界限[-0.03,+0.03]（±3分），两个单侧检验alpha=0.05，联合p取两者最大值，并报告90%配对t区间。采用statsmodels.ttost_paired；此为补充等效检验，不加入上述三项差异检验的Holm集合。只有两个单侧检验均通过才判等效，差异不显著不等于等效。实现依据：https://www.statsmodels.org/stable/generated/statsmodels.stats.weightstats.ttost_paired.html 。

敏感性分析使用vsi_v1按场景聚类bootstrap（1000次、seed0），抽样场景并保留被抽场景的全部题，按题加权合并，报告各确证差值的聚类95%CI。相同场景池限制外推。

## 4. 描述性分析

- D1：R_U32 − R_G32，描述选帧方式的影响。
- D2：按8个任务分别报告H1/H2差值及配对bootstrap 95%CI；另报选择/数值格式分组。
- D3：各图像条件 − T_0，逐题配对差值及95%CI。
- D4：仅debiased成员子集报告H1/H2/H3；当前子集为空，标记不适用。
- 描述性分析不做多重校正，不作额外确证声明。
- 每条件报告平均输入/输出token、响应耗时；全轮报告所有尝试的tokens、重试、超时、usage估价与未知计费预留。

## 5. 试跑、失败、预算与运行

10道留出题×5条件=50格试跑，正式题不用于调参。解析直接复用vsi_v1_scoring.parsed_answer。链路失败按无法解析计入试跑门槛；失败率>5%（至少3/50）或预计总费用>¥22即停，不发正式请求。预估按每条件实测平均用量推算570题，再加试跑费用及未知请求预留。

正式570×5=2850格。同题五条件在请求计划中连续排列；4个工作线程按计划派发，允许在途重叠。每50题结束写checkpoint并提交。复用vsi_v1的Client/analysis_v2请求、重试、预算预留和断点机制：每格初次+最多3次重试，失败尝试完整保留；HTTP429并发降至2；401/403、账户错误、模型/哈希不一致等停止。未知完成的已派发尝试停止等待明确恢复处理，不自动重发。已成功/最终失败的格子不重发。

本轮仅千问：输入¥1/百万token、输出¥10/百万token，与vsi_v1相同。预算¥25，按已知usage费用+未知用量保守预留+在途预留控制，在下一次预留会超限前停止派发、等待在途落盘并写PAUSE_NOTE.md。失败请求可能计费，不假设为零，不删除。

正式链路失败仅从涉及该条件的配对比较中剔除，并记入exclusions.json；成功请求的解析无效答案保留分母、按官方评分处理。条件自身汇总使用其成功请求；配对检验只用共同成功题，报告各自n。全部正式格终结且attempt_start/attempt一致后才能读取参考答案。

运行前冻结预注册、代码、请求清单、数据来源/图像SHA256；运行时校验。nohup+caffeinate -dimsu，单实例后台流程。只提交代码、清单、哈希和结果（含汇总QA拼图），不提交.env、视频、逐帧输入或数据集文件。GitHub临时不可用时保留本地提交并记录错误，后续正常推送；远端分歧停止，不强推。

## 6. 报告

README前半部分固定包括：五条件逐题均分/任务均分/选择准确率/MRA/平均输入token；H1–H3差值、95%CI、Holm p、场景聚类CI及H3 TOST；分任务H1/H2；D1/D3；FRAME_MATCH视频起点覆盖结论。另附花费、排除和局限。全部pytest按vsi_v1的逐文件隔离方法运行通过后提交推送main。无额外调参或事后选方案。
