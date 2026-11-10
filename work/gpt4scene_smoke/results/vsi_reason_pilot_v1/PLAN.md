# vsi_reason_pilot_v1 冻结开发计划

2026-11-10，Asia/Hong_Kong。本轮为开发探索，不是确证。计划先落盘并冻结SHA256，代码、清单和图像随后在任何模型请求前冻结。之后不改计划；必要修改另写AMENDMENT.md。失败、中断和每次尝试均保留。

## 1. 范围与输入

只使用vsi_v2的570道开发题中的object_abs_distance 83题、object_size_estimation 108题、room_size_estimation 14题、object_counting 60题，总共265题。不使用vsi_v2原有10道pilot，也不读取其他实验的保留题参考或模型结果。推理、试跑门槛判断、输入准备均不读取ground_truth；全部运行终结后才按这265个ID过滤开发pruned parquet评分。

模型固定qwen3.6-plus-2026-04-02，北京原endpoint，temperature=0、top_p=1；不添加seed、thinking_budget、reasoning_effort或新提示。历史对照来自vsi_v3的R_G32、vsi_objlist_v1的q36_RL（R+L），两者均关闭思考，max_tokens=256。仅用于最终配对评分，不重发。历史已有score字段不代替本轮官方评分。

新条件、顺序固定：TH、TH+L（代码标签THL）、U32、U64。TH逐字节复用vsi_v3 R_G32的prompt、32帧文件及顺序；TH+L逐字节复用vsi_objlist_v1 q36_RL的prompt、图片及顺序，并用原HEADER_R版本(b)及原清单格式校验。TH/TH+L只开启enable_thinking=true，将max_tokens改4096；为可靠获取思考和末尾usage，使用stream=true、stream_options.include_usage=true。最终content和reasoning_content分开拼接保存。关思考的U32/U64沿用max_tokens=256、非流式调用；prompt与R_G32完全相同。所有图片先于文字，每图独立image_url；编码和参数沿用原Qwen请求层，不添加detail等新图像参数。

U32复用vsi_v2 R_U32文件/顺序。U64对同一场景同一原视频取np.rint(np.linspace(0,总帧数-1,64)).astype(int)，检查总帧数与视频哈希。RGB、PIL NEAREST、长边512、JPEG质量95，直接复用vsi_v2_frames.prepare_api_image；新帧仅写本轮local_data，不提交视频/图像/标注。先生成少量拼图并核对画面正常。任何缺图不换题。

## 2. 试跑与正式队列

在各题型按ID排序后，以random.Random(0)按上述题型顺序各抽5题，共20题；分型轮流排列，每题四条件连续进入队列。该80格使用正式cell_id，与之后结果合并，绝不重跑。剩余245题用同一固定seed随机排序；同题四条件相邻。清单和哈希在请求前保存。

仅用试跑的最终content调用vsi_v1_scoring.parsed_answer；不从思考中提取答案，也不加新正则/清洗。每个思考条件分别统计解析失败、finish_reason=length截断，以及两者并集。任一思考条件的并集比例>10%则停止；合计也报告。链路失败/不完整流按无法解析处理；200但无法解析或length是终结结果，不因答案质量重试。缺usage或不能拆分思考token时如实记null，不用字符数冒充token；缺usage仍保留预留，若不能为任何条件×题型建立已知usage均值则停止费用门槛判断。

试跑费用按每条件×题型的实际总attempt已知usage费用/该格数得到均值，按正式四类的83/108/14/60题加权；不是把等额试跑简单乘265。总预计=已经发生的试跑已知费用+未知预留+各型剩余题数×该型条件均值，因此不把20题重复收费。若整轮预计>¥27停止；否则直接继续剩余980格。全部1060格使用同一输入和生成设置，不调参。

## 3. 预算、记录与恢复

本次已知usage估价+未知预留+在途预留≤¥30。北京标准价输入¥2/百万token，输出（思考+回答）¥12/百万token，输入须≤256000；不假定缓存折扣或免费额度。completion_tokens已包含reasoning，不能重复计费。保存完整usage、model、system_fingerprint（如有）、content、reasoning_content、finish_reason、HTTP状态、用量明细、每次耗时和错误。回答token从text_tokens或completion_tokens减reasoning_tokens计算；未提供reasoning细分时该拆分为未知。关闭思考且无思考内容时reasoning=0、回答=completion_tokens。

max_tokens对本模型只限制最终回答，不限制思维链；保持用户参数，不增设思考上限。思考每次预留=(保守输入上界×2)+(81920+4096)×12，非思考=(输入上界×2)+256×12，单位微元。输入上界=500×图片数+prompt UTF-8字节数+1024，并限制在256000内。完整成功usage结算并释放余量；失败/中断未知费用保留原上界（已知部分不重复累计）。若观察用量超过预留或模型版本/关闭思考状态不符，停止新派发。

并发4；429出现降到2并记录。链路错误、408/409/429/5xx最多重试3次（总4次），退避1/2/4秒；401/403及参数类错误停止，不换模型/条件。连接超时20秒，响应/流静默超时180秒；流式保存已收chunks，异常和缺终结标志不作为完整答案。恢复时已完成/最终失败不重发；已落盘失败按原余下attempt继续。attempt_start存在而结果未落盘时，单独记录unknown_completion、保留预留并停止，等待明确恢复处理，不擅自重复收费。

nohup+caffeinate -dimsu脱离会话运行，run.pid记录进程；锁防止重复启动。SIGTERM/SIGINT先停止派发、等在途返回并落盘后退出。每格写checkpoint，定期保存并提交；预算停下后不再派发。key仅从.gitignore已排除的.env读取，日志/记录/提交均不含key。

## 4. 评分与固定比较

复用vsi_v1_scoring.py官方数值解析和MRA（上游commit 51e089c3ae69b9435e9489058610f5b3964c56a8）。模型最终content原样评分；无法解析按原规则0分，length仍按返回最终content评分并另列截断数，不排除。链路终结失败同样保留总分母、以空最终答案0分，并单列；若预算/安全停止导致未完成，则不把未开始当失败，不作265题门槛判定，只报告停止进度，等待指示。

每条件报告四题型均值及全部265题逐题平均（不是四类等权平均）。固定比较：TH−R_G32；TH+L−TH；TH+L−R_G32；U32−R_G32；U64−U32。交互=[TH+L−TH]−[R+L−R_G32]。每项在四类和合计分别计算配对差，复用metric_tool_check_v1.paired_ci，1000次、seed0、百分位95%CI；场景聚类bootstrap抽场景并拼接其所有题，仍按题平均。交互直接对同题四项对比分数重采样，不拼接不同题或独立CI。

门槛仅用于265题合计：差值≥3分且按题CI下限严格>0，标记值得带去新数据确证；否则不通过。五项比较及交互同样展示，分型只描述不另行门槛选择。不做多重校正，不能当确证。历史对照来自不同时间，模型后端差异/思考条件更大回答上限都是局限，不能把变化全部归因于纯思考开关。

报告各条件平均输入、思考/回答token、单题成本、不能解析数、截断数、链路失败数、实际尝试成本和未知预留。历史对照费用单列且不计本次预算。若阶段门槛停止，写PILOT/PAUSE_NOTE/README、保留全部记录并提交，不产生不完整的正式效果结论。成功完成则评分、pytest通过后提交推送main；不提交.env、锁、PID、原数据或图片。

## 5. 依据

核对日期2026-11-10：[模型版本、价格和最大思维链](https://help.aliyun.com/zh/model-studio/qwen3-6-plus)；[max_tokens、流式usage及reasoning_tokens定义](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)。按该日期公开标准价估算，非控制台最终扣费。
