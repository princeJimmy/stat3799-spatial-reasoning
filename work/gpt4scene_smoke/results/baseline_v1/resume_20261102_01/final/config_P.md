# 配置P及与论文的差异

- 模型：北京`qwen3-vl-plus`浮动API别名，无本地权重/微调；论文HDM为ScanAlign微调Qwen2-VL-7B。服务端固定checkpoint版本未知。
- 输入：作者公开`selected_images_mark_3D_val_32.json`所列全部32帧，加该场景的1张BEV，共33张独立图像，不拼图。BEV在前，帧按公开索引顺序，文本最后，沿用上游开源输入顺序。
- 分辨率：每张最长边512，保持宽高比，NEAREST，与上游`preprocess_image_nearest`一致。原始帧1296×968时实际512×382，不声称是论文描述的512×490；具体尺寸及图像哈希随输入记录保存。BEV也按最长边512，论文BEV独立分辨率未知。
- 标记：直接复用作者带编号图片，包含帧及BEV；未自行重新分割或重画。方法说明为Mask3D预测实例。
- Prompt：原始数据`prompt`后追加`Answer in a short English word or phrase. Do not answer using an object ID.`，图像后放文本，没有few-shot或工具。保留原问题附带的短答案指令。未采用论文闭源图4的两个格式示例、编号答案包装与额外清理规则；图4未明确后处理是否需要另一次模型调用。
- 参数：temperature=0、top_p=1、enable_thinking=False、max_tokens=256。上游本地模型代码只显式指定max_new_tokens=128，本次按A/P一致原则使用256。
- 多图上限：[阿里云视觉文档](https://help.aliyun.com/zh/model-studio/vision/)列Qwen3-VL多图上限256张。33张未超过；各请求的实际序列化体积检查小于16MiB。未因图像数主动减帧。Token限额：[模型页](https://help.aliyun.com/zh/model-studio/qwen3-vl-plus)输入上限260096，预估远低于此值；真正usage以响应为准。
- 评测：固定500题分层子集，而非论文全量ScanQA val。结果只能作带设置差异的参考对比。

A使用paired10完全相同的选8帧算法、256格/4列拼图、Frame标题、JPEG质量95和逐字短答案prompt；本轮按要求显式固定temperature/top_p，paired10未显式设置这两项。A/P同时改变帧数、图像尺寸、BEV、输入组织和必要prompt，不是单一因素消融。
