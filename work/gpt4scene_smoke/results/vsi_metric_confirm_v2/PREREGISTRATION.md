# vsi_metric_confirm_v2 预注册

日期：2026-11-10，Asia/Hong_Kong。先冻结方法及工具输出，再提交本预注册与SHA256、推送main，之后才允许任何本轮模型请求。预注册提交后不改；偏离另写AMENDMENT.md。旧实验代码、结果、结论不改。

## 1. 新题范围与数据接触披露

官方VSI-Bench debiased，版本3a6a1cf9ac54c403509b15260897cc6ddc41b408，仅dataset=scannet；完整扫描ID须属于vsi_v1/FEASIBILITY.md因缺少GPT4Scene输入被排除的40个扫描。只取object_abs_distance、room_size_estimation，全部使用，不按答案筛选。不用_00替换_01/_02/_04。

40个完整ID均在固定Mask3D属性文件中。两种题共126题（距离96、面积30），涉及38个扫描；scene0488_01、scene0671_01没有这两种题，仍建清单及抽帧，但不产生正式请求。与vsi_v1/vsi_v2的问题ID不重叠；与旧46个VSI场景的完整扫描ID、去掉后缀的房间前缀均不重叠。SELECTION.md逐扫描列出题数。

历史代码核查发现：旧vsi_v1_analysis.reference_rows和vsi_v2_analysis.reference_rows曾把整个debiased的ground_truth列载入内存，再按旧入选ID评分。本轮题没有参加旧VSI推理/评分，但不能严格称参考值从未被读取。原metric_tool_check_v2查论文时，搜索工具也曾自动呈现公开示例答案。以上是访问限制，不是依据新题得分修改方案。本次只投影id/dataset/scene_name/question_type/question/options；没有读取本轮参考值。只有全部本轮正式格终结、写入RUN_CLOSED.json并核验哈希后，分析程序才能按本轮126个ID过滤读取参考列。

## 2. 固定工具与输入

metric_tool_check_v2原代码、规范化、同义词表、中心词匹配、连通分量合并、最近框距离和XY投影凸包面积，直接调用原函数，SHA256须与vsi_metric_confirm_v1/freeze.json及metric_tool_check_v2原冻结记录同时相同。method_freeze.json先于题目投影及工具计算写入；工具结果tool_answers.json、清单、输入、提示、新代码和全部图片哈希写入freeze.json，运行前及每次请求校验。无论结果如何不调规则。

清单原样调用objlist_v1.build：原函数前100个有框实例，去ceiling/floor/wall，同类中心距离<0.25米去重保留较低ID，原坐标两位小数。度量函数再按原规则合并相交或中心距离<0.5米的候选；距离主方法V_unique仅取唯一分量，V_largest体积最大分量仅作次要。共用实例等未覆盖原因保持原逻辑。面积按所有清单框的水平投影凸包计算。工具零值仍算覆盖。

不含参考的覆盖结果已固定：距离V_unique21/96，V_largest78/96；面积30/30。提示使用V_unique，未覆盖不额外请求；HYB离线以工具完整精度作答，未覆盖复用同题同模型新基线。

R_U32从VSI原视频按np.rint(np.linspace(0,N-1,32))选取（NumPy半偶舍入）；包含首尾，按时间顺序。视频来自同版本scannet.zip并核对完整SHA256，仅解压完整扫描ID匹配的视频。图像直接调用vsi_v2_frames.prepare_api_image：RGB、PIL NEAREST长边512、JPEG95，不加BEV。40×32=1280帧解码通过；随机种子0选6帧拼接并助手目视检查，记录在frame_qa.md。没有因为模糊换帧；此检查不证明几何或完整覆盖。

## 3. 模型、条件与提示

q3=qwen3-vl-plus；q36=qwen3.6-plus-2026-04-02。北京原端点及本地.env密钥；temperature=0、top_p=1、enable_thinking=false、max_tokens=256，其他参数和vsi_metric_confirm_v1一致。每条保存完整返回、model、usage和finish_reason；图片先于文字，顺序与冻结清单相同。

每个模型：
- R_U32：全部126题新跑，不复用旧模型答案。
- R_U32+H：工具V_unique覆盖的51题新跑，其余75题直接复用R_U32响应，不新增请求。
- HYB(V_unique)：离线工具覆盖用工具数值，否则原基线答案；无API调用。
- HYB(V_largest)：次要离线版本，不影响主方法、提示条件或运行。

题目提示直接用vsi_v2.prompt。只在提示条件，在原提示前加下列与v1逐字相同的句子，后接两个换行：

> A 3D reconstruction of this room estimates the answer to be about {value} {unit}. This estimate can be wrong; use it together with the images.

value保留两位小数；距离unit=meters，面积unit=square meters。原提示后缀、问题及选项不变。尺寸题不纳入。

## 4. 试跑、调度与预算

从570题开发集按ID排序，在V_unique覆盖的距离/面积题中，用random.Random(0)依次抽3道距离、2道面积，两个模型各发5次R_U32+H，共10格；试跑图像直接复用vsi_v2对应的R_U32原图及SHA256。只按题型和覆盖选题，不看任何答案或得分。

官方首token解析失败或链路失败超过5%（10格中任一失败）则停止；截断单列，若仍能按官方规则解析，不改参数、不补发。按两模型试跑已知usage的各自均值，乘各模型177个正式请求（126基线+51提示），再加试跑已知费用及未知预留，整轮估价>¥10时停止；任一模型没有有效usage也停止。估价以含提示32图请求均值估算所有正式格，不减去提示token，不假设重试免费。

硬上限为本轮已知usage估价+未知预留≤¥12。q3输入¥1/百万、输出¥10/百万；q36输入¥2/百万、输出¥12/百万。沿用v1每次请求前原子预留：输入上界250×32+提示UTF-8字节数+128，加256输出，按各模型单价。每次重试另预留；已知失败和未落盘尝试保留未确定费用，不自动释放。费用是按用量的估价，不是控制台实扣账单。

顺序：先完成两个模型全部R_U32，再跑覆盖题的R_U32+H；同题两模型相邻。并发4，nohup+caffeinate后台执行；遇429降至2并记录。沿用原引擎连接20秒/响应180秒、初始+最多3次预定重试、1/2/4秒退避。401/403、模型不符、缺usage、思考内容或超过预留等异常停止。已完成/终结失败格不重发；有开始而无结果的unknown_completion保留并停止自动恢复。所有失败与尝试保留，检查点每50题提交推送。252基线+102提示=354正式格，另10试跑格。

## 5. 评分与三项确证假设

主指标为逐题MRA，直接复用vsi_v1_scoring的官方实现及答案解析，不修正阈值或后处理。代码来源vision-x-nyu/thinking-in-space提交51e089c3ae69b9435e9489058610f5b3964c56a8。分数0–1计算，报告乘100。

以下三项双侧检验，α=0.05，三项一起Holm校正：
- H1（主）：距离，q36，HYB(V_unique) − R_U32 ≠ 0。
- H2：面积，q36，HYB − R_U32 ≠ 0。
- H3：距离，q36，R_U32+H − R_U32 ≠ 0。

直接复用vsi_v1_analysis.inference/holm：按题配对bootstrap1000次、seed0、百分位95%CI；按题配对符号置换10000次、seed0，双侧p=(极端次数+1)/10001。另按场景聚类bootstrap1000次、seed0，抽取场景并保留每个被抽场景所有题，以逐题均值给CI。区间不做多重比较调整；确证判断只看本次Holm结果，正向改善还须差值>0。

终结transport_failure仅从涉及条件的配对比较排除，并在exclusions.json记录。混合方法以基线成功为条件，避免填补基线链路失败；提示覆盖题如失败，不回填基线；未覆盖提示严格复用基线。有效HTTP200的解析失败/UNKNOWN保留在分母，使用冻结官方评分；截断单列不重试。不提前看得分；预算或链路中断先暂停，不输出未完成确证结论。

## 6. 次要分析与预定合并

q3同样三项（距离HYB、面积HYB、距离提示）只作次要描述，给配对差值、逐题及场景CI，不另作确证判定。报告两个模型V_largest版本、V_unique/V_largest覆盖率，以及各方法MRA和有效题数。可描述HYB−提示差，但不据此断言模型内部是否使用工具。

预先指定固定效应合并，仅q36三项：本次H1与v1 H1，本次H2与v1 H3，本次H3与v1 H5对应（v1为R_G32）。每轮在其配对题上构造逐题差值d，估计Δ=mean(d)，抽样方差v=sample_var(d,ddof=1)/n。权重w=1/v；合并Δ=ΣwΔ/Σw，SE=sqrt(1/Σw)，95%CI=Δ±1.959963984540054×SE。保存两轮n、方差、权重。若任一轮n<2或方差≤0，则标记不可估计，不临时加常数。使用各轮冻结结果，不改v1分数或结论。

合并只是补充，不影响本次三个假设的Holm家族或确证判断。它采用题目层面抽样方差及固定共同效应假设，不替代场景聚类敏感性分析。两轮帧选法不同（本轮均匀R_U32，v1为GPT4Scene选择位置的R_G32），因此合并效应解释有局限。

## 7. 局限与交付

虽候选为新完整扫描及新房间前缀，历史整份参考列载入使“完全未触及参考”不能保证；详见第1节。同义词表在开发集制定，未在这126题调整。Mask3D误检、漏检和几何误差，去掉墙/地板后凸包只是间接房间面积；HYB是程序替模型作答；提示两位小数与HYB完整精度不同。

报告每模型×题型×方法的MRA/n，H1–H3及Holm/场景CI，q3与V_largest次要结果、固定效应合并、覆盖率、调用/重试/token/费用/排除情况。完整pytest通过后推送main。只提交代码、清单、哈希、结果和六帧质控拼图，不提交.env、数据集标注、视频或单帧文件。
