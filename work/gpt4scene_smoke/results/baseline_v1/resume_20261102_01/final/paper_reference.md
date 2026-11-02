# GPT4Scene：ScanQA参考设置与数值

核查时间：2026-11-02。来源：[论文v4](https://arxiv.org/html/2501.01428v4) §3.2、§4.2、表2/3/12、附录A；本地上游 `work/literature_code/GPT4Scene-and-VLN-R1/README.md`、`evaluate/qwen2_vl.py::bulid_message / get_response_qwen`、`evaluate/configs/eval_configs.py`。数字均按论文百分制列示，CIDEr亦为原表尺度。

|模型/设置|ScanQA EM@1|BLEU-1|BLEU-2|BLEU-3|BLEU-4|METEOR|ROUGE|CIDEr|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Qwen2-VL-7B 未微调基座|19.0|27.8|13.6|6.3|3.0|11.4|29.3|53.9|
|Qwen2-VL-7B +GPT4Scene zero-shot|未知|未知|未知|未知|未知|未知|31.7|未知|
|GPT-4o 视频zero-shot|未知|未知|未知|未知|未知|未知|32.6|未知|
|GPT-4o +GPT4Scene zero-shot|未知|未知|未知|未知|未知|未知|37.7|未知|
|Qwen2-VL-7B GPT4Scene微调 base|25.5|43.4|29.3|20.9|14.6|17.7|43.6|90.9|
|同上 HD|26.3|41.9|28.6|21.6|15.9|17.6|43.6|89.9|
|同上 HDM|28.2|44.4|30.3|22.3|15.5|18.9|46.5|96.3|

出处：zero-shot列为表2；完整微调指标为表12。表3右侧的EM-1/EM-R1属于SQA3D，不能误作ScanQA数值。ScanQA refined EM的论文数值未知。论文ROUGE列在本地实现对应ROUGE_L。

输入：base为8帧、128×123；HD为512×490；HDM为32帧、512×490。闭源zero-shot将8帧拼成2×4图，再提供BEV；开源路线使用分开的帧。帧与BEV的STO标记来自Mask3D预测实例在三维/二维投影，不是本次使用GT实例标签重新绘制。论文的zero-shot与微调输入设置应分别理解。

Prompt：已查看附录A图4，原始模板图保存为[paper_closed_source_prompts.png](paper_closed_source_prompts.png)，[原始出处](https://arxiv.org/html/2501.01428v4/fig_closed_source_prompts.png)。闭源system说明带标记2×4等间隔视频拼图、BEV及跨图一致编号；ScanQA任务要求引用物体而非编号，颜色/数量1–5词，空间回答不超过10词，小写、无标点、阿拉伯数字，并用问题编号组织答案，附有两个格式示例。图4后处理还移除编号包装、处理单复数、冗余形容词、标点/空格和大小写差异；是否通过额外模型调用清理，原图未明确。此处概述模板，不把其后处理与本地严格EM混为一谈。

本地开源`bulid_message`逐张放入图像，最后加入数据条目的`prompt`。ScanQA条目本身带有 `Answer the question using a single word or phrase.`，未发现另加system模板。`get_response_qwen`设置`max_new_tokens=128`，其余生成参数在此函数未指定。上游配置`resolution=512`；图像函数按最长边缩放，和论文所写512×490并不完全一致。

本次A/P均为API模型Qwen3-VL-Plus，无本地微调权重；500题分层子集排除了历史23场景，并非完整val。P采用HDM式视觉输入，不是论文GPT-4o zero-shot输入的逐项复现；模型、样本和解码差异均影响横向可比性。
