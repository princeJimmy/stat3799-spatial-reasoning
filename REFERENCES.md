# 文献与第三方源码来源

本索引对应项目起始讨论的 9 篇文献，并记录当前本地收录的源码快照。论文标题、链接与来源分为“用户提供”及“本地作者 README 已列出”；此次备份未联网重新核验，没有下载新论文、权重或数据，也没有执行第三方代码。链接存在不表示对应 PDF 已纳入备份，源码存在也不表示已经完整复现论文。

## 起始 9 篇文献与本地对应关系

| 文献 | 论文链接与来源 | 本地对应路径与核对状态 |
| --- | --- | --- |
| LLaVA-3D | [arXiv:2409.18125](https://arxiv.org/abs/2409.18125)，用户提供且本地 README 列出 | `work/literature_code/LLaVA-3D/`。README 标题为 *LLaVA-3D: A Simple yet Effective Pathway to Empowering LMMs with 3D Capabilities*；其 BibTeX 使用 *3D-awareness*，标题差异按原文保留 |
| GPT4Scene: Understand 3D Scenes from Videos with Vision-Language Models | [arXiv:2501.01428](https://arxiv.org/abs/2501.01428)，用户提供且本地 README 列出 | `work/literature_code/GPT4Scene-and-VLN-R1/`；本项目轻量实验代码在 `work/gpt4scene_smoke/`，其结果并非完整论文复现 |
| Learning from Videos for 3D World: Enhancing MLLMs with 3D Vision Geometry Priors（VG-LLM） | [arXiv:2505.24625](https://arxiv.org/abs/2505.24625)，用户提供且本地 README 列出 | `work/literature_code/VG-LLM/` |
| Trace, Verify, and Correct | [arXiv:2608.04759](https://arxiv.org/abs/2608.04759)，用户提供链接，未重新核验 | 本地未收录独立源码；在当前 9 个直接第三方目录的顶层 README 中未找到该论文链接，作者与完整题名未重新核实 |
| Spatial Memory Agent | [arXiv:2608.12743](https://arxiv.org/abs/2608.12743)，用户提供链接，未重新核验 | 本地未收录独立源码；在当前 9 个直接第三方目录的顶层 README 中未找到该论文链接，作者与完整题名未重新核实 |
| SpaceTools: Tool-Augmented Spatial Reasoning via Double Interactive RL | [arXiv:2512.04069](https://arxiv.org/abs/2512.04069)，用户提供且本地 README 列出 | `work/literature_code/SpaceTools/`，以及并列的 `SpaceTools-SFT/`、`SpaceTools-RL/`、`SpaceTools-Toolshed/`。这是同一论文的主仓与组件，不是 4 篇论文 |
| SpatialCLI: Learning to Reason With Spatial Tools, Then Without Them | [arXiv:2607.27703](https://arxiv.org/abs/2607.27703)，用户提供且本地 README 列出 | `work/literature_code/SpatialCLI/`；包含训练与工具后端的嵌套第三方实现 |
| World2Mind: Cognition Toolkit for Allocentric Spatial Reasoning in Foundation Models | [arXiv:2603.09774](https://arxiv.org/abs/2603.09774)，用户提供且本地 AlloSpatial README 列出 | `work/literature_code/AlloSpatial/world2mind/`。上游目录现名为 AlloSpatial，其 README 将 World2Mind 作为早期工作与组成部分 |
| AlloSpatial | [arXiv:2606.08952](https://arxiv.org/abs/2606.08952)，用户提供链接，未重新核验 | `work/literature_code/AlloSpatial/` 顶层 README 标题为 *AlloSpatial: An Agentic Harness Framework for Spatial Reasoning in Foundation Models*，但其中论文链接及 BibTeX 指向 World2Mind 的 `2603.09774`，未找到 `2606.08952`。因此只能确认收录名为 AlloSpatial 的上游目录，不能断言该快照与所给 AlloSpatial 论文版本一一对应；本地未收录可单独核实该论文版本的独立源码 |

从本地 README 可直接核对的作者：LLaVA-3D 为 Chenming Zhu、Tai Wang、Wenwei Zhang、Jiangmiao Pang、Xihui Liu；GPT4Scene 为 Zhangyang Qi、Zhixiong Zhang、Ye Fang、Jiaqi Wang、Hengshuang Zhao；VG-LLM 为 Duo Zheng、Shijia Huang、Yanyang Li、Liwei Wang；SpaceTools 为 Siyi Chen、Mikaela Angelina Uy、Chan Hee Song、Faisal Ladhak、Adithyavairavan Murali、Qing Qu、Stan Birchfield、Valts Blukis、Jonathan Tremblay。World2Mind 的本地 BibTeX 为 Shouwei Ruan、Bin Wang、Zhenyu Wu、Qihui Zhu、Yuxiang Zhang、Hang Su、Yubin Wang。SpatialCLI 作者完整列表请以其 README 原始 BibTeX 为准（本地条目含 `and others`，不在此补全）。

## 已收录的 9 个直接第三方目录

下列原仓地址与提交通过本地 Git 元数据只读取得；没有从网络拉取更新。URL 规范化为不含用户名、密码、查询参数和片段的 HTTPS 形式。提交号说明读取到的 HEAD 来源，不保证所有文件均等于上游发布包；最终收录文件和可能的本地修改以导出清单为准。各目录原始 README 已随源码保留。

| 本地目录（均在 `work/literature_code/`） | 原仓 | 本地 HEAD |
| --- | --- | --- |
| `LLaVA-3D/` | [ZCMax/LLaVA-3D](https://github.com/ZCMax/LLaVA-3D) | `91d979dca9998174c8eda50744de8da448e0ba0c` |
| `GPT4Scene-and-VLN-R1/` | [Qi-Zhangyang/GPT4Scene-and-VLN-R1](https://github.com/Qi-Zhangyang/GPT4Scene-and-VLN-R1) | `988e7f345f24197f61948752542fdc1f9fadc1b5` |
| `VG-LLM/` | [LaVi-Lab/VG-LLM](https://github.com/LaVi-Lab/VG-LLM) | `c77fd1d7c0d9c69529bc4fb303a3ca8d391f0803` |
| `SpaceTools/` | [spacetools/SpaceTools](https://github.com/spacetools/SpaceTools) | `17d585539b6cc32f2b3c068ea2591762b4583fd9` |
| `SpaceTools-SFT/` | [ChicyChen/SpaceTools-SFT](https://github.com/ChicyChen/SpaceTools-SFT) | `b7ebbf320bb130c230856e61107a566bc119e4d8` |
| `SpaceTools-RL/` | [ChicyChen/SpaceTools-RL](https://github.com/ChicyChen/SpaceTools-RL) | `54270e82443d3d2a4c2a737c2d3b33314a991fcc` |
| `SpaceTools-Toolshed/` | [NVlabs/SpaceTools-Toolshed](https://github.com/NVlabs/SpaceTools-Toolshed) | `4f0512d092f53abc1e6c5c934245bf83a211466a` |
| `AlloSpatial/` | [Heathcliff-saku/AlloSpatial](https://github.com/Heathcliff-saku/AlloSpatial) | `5731a630a8a2276d2d0dcb68c7be65194b7901e9` |
| `SpatialCLI/` | [IANNXANG/SpatialCLI](https://github.com/IANNXANG/SpatialCLI) | `9cfa3ebd6cc112aa508b83f9d2bb11eabce97c41` |

SpaceTools 顶层 README 说明 SFT 为 LLaMA-Factory fork、RL 为 verl fork。SFT 自身 README 标注上游 `LLaMA-Factory v0.9.5-dev`，RL 自身 README 标注 `verl v0.8.0-dev`；这两项是作者 README 的来源说明，精确快照以表中提交为准。

## 许可证文件与声明位置

| 目录 | 当前本地许可证位置/声明 |
| --- | --- |
| `GPT4Scene-and-VLN-R1/` | [LICENSE](work/literature_code/GPT4Scene-and-VLN-R1/LICENSE)，Apache-2.0；嵌套内容另有 `VLN-Ego-making/LICENSE`、`VLN-Ego-making/habitat-lab/LICENSE` |
| `LLaVA-3D/` | 未找到独立 LICENSE 文件；[README.md](work/literature_code/LLaVA-3D/README.md) 的 License 段落声明 CC BY-NC-SA 4.0，保留该声明，不能假设 MIT/Apache |
| `VG-LLM/` | 当前本地未找到独立 LICENSE 文件；不能据此推定自由再许可 |
| `SpaceTools/` | 当前本地未找到独立 LICENSE 文件；各组件分别保留自己的许可证 |
| `SpaceTools-SFT/` | [LICENSE](work/literature_code/SpaceTools-SFT/LICENSE)，Apache-2.0 |
| `SpaceTools-RL/` | [LICENSE](work/literature_code/SpaceTools-RL/LICENSE)，Apache-2.0 |
| `SpaceTools-Toolshed/` | [LICENSE](work/literature_code/SpaceTools-Toolshed/LICENSE)，NVIDIA 原始条款，含非商业用途限制；不把它改写成 MIT/Apache |
| `AlloSpatial/` | [LICENSE](work/literature_code/AlloSpatial/LICENSE)，Apache-2.0；嵌套评估框架另有 `lmms-eval/LICENSE` |
| `SpatialCLI/` | [LICENSE](work/literature_code/SpatialCLI/LICENSE)，第一方代码 MIT；README 明确第三方源码、权重、数据和其他资产适用各自许可 |

SpatialCLI 当前本地还保留以下嵌套许可证位置：

- `work/literature_code/SpatialCLI/train/verl/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/Orient-Anything-V2/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/vggt/LICENSE.txt`
- `work/literature_code/SpatialCLI/tool_servers/third_party/GroundingDINO/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/sam3/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/LocateAnything/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/Depth-Anything-3/LICENSE`

源码许可不自动涵盖外部模型权重、数据集或论文图片的全部使用权限；本仓库保留原声明，不替作者重新授权。

## 其他已有基础文献与同仓文献

这些条目是已有材料中的额外背景，不替代上面的起始 9 篇：

- CLIP：Radford 等，*Learning Transferable Visual Models From Natural Language Supervision*。[论文页](https://proceedings.mlr.press/v139/radford21a.html) 来自 `course_materials/first_meeting/update_reading.mjs`；当前没有独立 CLIP 源码目录。
- SAM：Kirillov 等，*Segment Anything*。[论文](https://arxiv.org/html/2304.02643v1)、[原始官方代码](https://github.com/facebookresearch/segment-anything) 来自同一会议脚本；当前没有独立原始 SAM 源码目录。SpatialCLI 下的 `sam3` 不能据此等同于原始 SAM 实现。
- 3DGS：Kerbl 等，*3D Gaussian Splatting for Real-Time Radiance Field Rendering*。[论文](https://arxiv.org/html/2308.04079v1)、[项目页](https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/) 来自同一会议脚本；当前没有独立 3DGS 源码目录。
- VLN-R1：*Vision-Language Navigation via Reinforcement Fine-Tuning*，[arXiv:2506.17221](https://arxiv.org/abs/2506.17221)，来自 `work/literature_code/GPT4Scene-and-VLN-R1/README.md`，与 GPT4Scene 同仓。

本项目样例数据来源在进度汇报与获取记录中记为 [GPT4Scene-Val-Annotation](https://huggingface.co/datasets/alexzyqi/GPT4Scene-Val-Annotation)。目前保存的是已取得的验证标注与样例图像，不能表述成完整原始 ScanNet、完整训练数据、全部模型权重或全部论文 PDF 已收录。离线协议修订的 `metadata_findings.txt` 还明确记录：部分 mask、图像/深度/位姿与几何大包当时未下载。有关这些缺口，应保留历史事实。
