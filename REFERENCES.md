# 文献与第三方源码

这份清单是 2026-10-31 备份仓库时整理的，列出项目开始时讨论的 9 篇论文和仓库里收录的第三方源码。整理时没有联网重新核对，没有下载新的论文、权重或数据，也没有运行任何第三方代码。所以有链接不等于仓库里有 PDF，有源码也不等于复现过论文。

下文的“起始清单”指项目开始时拿到的论文链接，“作者 README”指对应源码目录里作者自己写的 README。

## 起始的 9 篇论文

| 论文 | 链接与来源 | 仓库里的位置与核对情况 |
| --- | --- | --- |
| LLaVA-3D | [arXiv:2409.18125](https://arxiv.org/abs/2409.18125)；起始清单给出，作者 README 也列出 | `work/literature_code/LLaVA-3D/`。README 里的标题是 *LLaVA-3D: A Simple yet Effective Pathway to Empowering LMMs with 3D Capabilities*，BibTeX 里写的是 *3D-awareness*；两处不一致，照原样保留 |
| GPT4Scene: Understand 3D Scenes from Videos with Vision-Language Models | [arXiv:2501.01428](https://arxiv.org/abs/2501.01428)；起始清单给出，作者 README 也列出 | `work/literature_code/GPT4Scene-and-VLN-R1/`。本项目自己的实验代码在 `work/gpt4scene_smoke/`，那里的结果不是对这篇论文的完整复现 |
| Learning from Videos for 3D World: Enhancing MLLMs with 3D Vision Geometry Priors（VG-LLM） | [arXiv:2505.24625](https://arxiv.org/abs/2505.24625)；起始清单给出，作者 README 也列出 | `work/literature_code/VG-LLM/` |
| Trace, Verify, and Correct | [arXiv:2608.04759](https://arxiv.org/abs/2608.04759)；起始清单给出，没有再核对 | 没有收录源码。9 个第三方目录的顶层 README 里都找不到这篇论文的链接，作者和完整题名也没有再核对 |
| Spatial Memory Agent | [arXiv:2608.12743](https://arxiv.org/abs/2608.12743)；起始清单给出，没有再核对 | 同上：没有收录源码，9 个第三方目录的顶层 README 里都找不到它的链接，作者和完整题名也没有再核对 |
| SpaceTools: Tool-Augmented Spatial Reasoning via Double Interactive RL | [arXiv:2512.04069](https://arxiv.org/abs/2512.04069)；起始清单给出，作者 README 也列出 | `work/literature_code/SpaceTools/`，旁边还有 `SpaceTools-SFT/`、`SpaceTools-RL/`、`SpaceTools-Toolshed/`。这四个目录是同一篇论文的主仓库和组件，不是 4 篇论文 |
| SpatialCLI: Learning to Reason With Spatial Tools, Then Without Them | [arXiv:2607.27703](https://arxiv.org/abs/2607.27703)；起始清单给出，作者 README 也列出 | `work/literature_code/SpatialCLI/`。里面还嵌套了训练框架和工具后端用到的其他第三方代码 |
| World2Mind: Cognition Toolkit for Allocentric Spatial Reasoning in Foundation Models | [arXiv:2603.09774](https://arxiv.org/abs/2603.09774)；起始清单给出，AlloSpatial 的 README 也列出 | `work/literature_code/AlloSpatial/world2mind/`。上游仓库现在叫 AlloSpatial，它的 README 把 World2Mind 当作早期工作，也是其中的一个组成部分 |
| AlloSpatial | [arXiv:2606.08952](https://arxiv.org/abs/2606.08952)；起始清单给出，没有再核对 | `work/literature_code/AlloSpatial/`。顶层 README 的标题是 *AlloSpatial: An Agentic Harness Framework for Spatial Reasoning in Foundation Models*，但里面的论文链接和 BibTeX 都指向 World2Mind 的 `2603.09774`，找不到 `2606.08952`。所以只能确认仓库收录了一个名叫 AlloSpatial 的上游目录，不能断定这份快照对应的就是这篇论文的版本；仓库里也没有别的源码能单独核对这个版本 |

本地 README 里能直接核对到的作者：

- LLaVA-3D：Chenming Zhu、Tai Wang、Wenwei Zhang、Jiangmiao Pang、Xihui Liu
- GPT4Scene：Zhangyang Qi、Zhixiong Zhang、Ye Fang、Jiaqi Wang、Hengshuang Zhao
- VG-LLM：Duo Zheng、Shijia Huang、Yanyang Li、Liwei Wang
- SpaceTools：Siyi Chen、Mikaela Angelina Uy、Chan Hee Song、Faisal Ladhak、Adithyavairavan Murali、Qing Qu、Stan Birchfield、Valts Blukis、Jonathan Tremblay
- World2Mind（按本地 BibTeX）：Shouwei Ruan、Bin Wang、Zhenyu Wu、Qihui Zhu、Yuxiang Zhang、Hang Su、Yubin Wang
- SpatialCLI：本地 BibTeX 条目写的是 `and others`，这里不补全；作者名单以它 README 里的原始 BibTeX 为准

## 收录的 9 个第三方源码目录

原仓库地址和提交号都是从本地 Git 元数据里读出来的，没有联网拉取更新。地址统一写成 HTTPS 形式，去掉了用户名、密码、查询参数和片段。提交号只说明读取时本地 HEAD 指向哪里，不保证每个文件都和上游发布的版本相同；实际收录了哪些文件、有没有本地改动，以导出清单为准。各目录原有的 README 都随源码保留。这张表只列直接收录的上游仓库，嵌套在里面的第三方代码不单独列出。

| 目录（都在 `work/literature_code/` 下） | 原仓库 | 本地 HEAD |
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

SpaceTools 的顶层 README 说明，SFT 是 LLaMA-Factory 的 fork，RL 是 verl 的 fork。两个组件各自的 README 分别写着上游版本 `LLaMA-Factory v0.9.5-dev` 和 `verl v0.8.0-dev`。这是作者对来源的说明，实际快照以表里的提交号为准。

## 许可证

| 目录 | 许可证文件或声明 |
| --- | --- |
| `GPT4Scene-and-VLN-R1/` | [LICENSE](work/literature_code/GPT4Scene-and-VLN-R1/LICENSE)，Apache-2.0。嵌套目录里另有 `VLN-Ego-making/LICENSE` 和 `VLN-Ego-making/habitat-lab/LICENSE` |
| `LLaVA-3D/` | 没有单独的 LICENSE 文件。[README.md](work/literature_code/LLaVA-3D/README.md) 的 License 一节声明 CC BY-NC-SA 4.0，照此保留，不能当成 MIT 或 Apache |
| `VG-LLM/` | 没有找到单独的 LICENSE 文件；没有许可证不代表可以随意再授权 |
| `SpaceTools/` | 主仓库没有单独的 LICENSE 文件；三个组件各有自己的许可证，见下面三行 |
| `SpaceTools-SFT/` | [LICENSE](work/literature_code/SpaceTools-SFT/LICENSE)，Apache-2.0 |
| `SpaceTools-RL/` | [LICENSE](work/literature_code/SpaceTools-RL/LICENSE)，Apache-2.0 |
| `SpaceTools-Toolshed/` | [LICENSE](work/literature_code/SpaceTools-Toolshed/LICENSE)，NVIDIA 自己的条款，带非商业用途限制；不能当成 MIT 或 Apache |
| `AlloSpatial/` | [LICENSE](work/literature_code/AlloSpatial/LICENSE)，Apache-2.0。嵌套的评测框架另有 `lmms-eval/LICENSE` |
| `SpatialCLI/` | [LICENSE](work/literature_code/SpatialCLI/LICENSE)：作者自己的代码用 MIT；README 写明第三方源码、权重、数据和其他资源各按自己的许可证 |

SpatialCLI 里面还有这些嵌套的许可证文件：

- `work/literature_code/SpatialCLI/train/verl/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/Orient-Anything-V2/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/vggt/LICENSE.txt`
- `work/literature_code/SpatialCLI/tool_servers/third_party/GroundingDINO/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/sam3/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/LocateAnything/LICENSE`
- `work/literature_code/SpatialCLI/tool_servers/third_party/Depth-Anything-3/LICENSE`

源码的许可证不自动覆盖外部模型权重、数据集或论文图片的使用。本仓库只保留原有声明，不替作者重新授权。

## 其他背景文献

下面几篇出现在已有材料里，只是补充背景，不算在上面的 9 篇之内：

- CLIP：Radford 等，*Learning Transferable Visual Models From Natural Language Supervision*。[论文页](https://proceedings.mlr.press/v139/radford21a.html)出自 `course_materials/first_meeting/update_reading.mjs`；仓库里没有 CLIP 的源码。
- SAM：Kirillov 等，*Segment Anything*。[论文](https://arxiv.org/html/2304.02643v1)和[官方代码](https://github.com/facebookresearch/segment-anything)出自同一个会议脚本；仓库里没有原版 SAM 的源码。SpatialCLI 下的 `sam3` 不能当作原版 SAM 的实现。
- 3DGS：Kerbl 等，*3D Gaussian Splatting for Real-Time Radiance Field Rendering*。[论文](https://arxiv.org/html/2308.04079v1)和[项目页](https://repo-sam.inria.fr/fungraph/3d-gaussian-splatting/)也出自这个会议脚本；仓库里没有 3DGS 的源码。
- VLN-R1：*Vision-Language Navigation via Reinforcement Fine-Tuning*，[arXiv:2506.17221](https://arxiv.org/abs/2506.17221)，出自 `work/literature_code/GPT4Scene-and-VLN-R1/README.md`，和 GPT4Scene 在同一个仓库里。

## 数据来源

项目样例数据的来源，在进度汇报和获取记录里记为 [GPT4Scene-Val-Annotation](https://huggingface.co/datasets/alexzyqi/GPT4Scene-Val-Annotation)。仓库里存的是已经拿到的验证集标注和样例图像，不能说成收录了完整的原始 ScanNet、完整训练数据、全部模型权重或全部论文 PDF。离线协议修订时的 `metadata_findings.txt` 也写明：部分 mask、图像/深度/位姿和几何大包当时没有下载。这些缺口按当时的情况如实保留。

面积题的事后复核用到了 ReVSI（Zhang 等，ICML 2026，[arXiv:2604.24300](https://arxiv.org/abs/2604.24300)）发布在 HuggingFace `3dlg-hcvc/ReVSI` 的房间边界标注（Apache-2.0）。仓库只收了本项目用到的场景面积，见 [area_posthoc_revsi](work/gpt4scene_smoke/results/area_posthoc_revsi/POSTHOC_REVSI.md)，许可证副本放在同一目录。
