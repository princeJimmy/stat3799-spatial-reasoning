<h1 align="center">SpatialCLI：先借助空间工具推理，再摆脱工具独立推理</h1>

<p align="center">
  <strong>调用空间工具，学习使用工具，内化工具能力。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> | <a href="README_CN.md"><strong>简体中文</strong></a>
</p>

<div align="center">
<a href="https://arxiv.org/abs/2607.27703"><img src="https://img.shields.io/badge/Paper-arXiv-red.svg?style=for-the-badge&logo=arxiv&logoColor=white" alt="论文"></a>
<a href="https://huggingface.co/ZYT-MFM/SpatialCLI-8B"><img src="https://img.shields.io/badge/Model-Hugging_Face-yellow.svg?style=for-the-badge&logo=huggingface&logoColor=%23FFD21E" alt="模型"></a>
<a href="https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data"><img src="https://img.shields.io/badge/Dataset-Hugging_Face-yellow.svg?style=for-the-badge&logo=huggingface&logoColor=%23FFD21E" alt="数据集"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge" alt="MIT 许可证"></a>
</div>

## 🧭 目录

- 🔥 [动态](#updates)
- 📖 [项目简介](#overview)
- ⚙️ [安装](#installation)
- 🧰 [空间工具](#spatial-tools)
- 🗂️ [模型与数据](#model-and-data)
- 👁️ [专家模型](#specialist-models)
- 📊 [评测](#evaluation)
- ⚡ [训练](#training)
- 📁 [仓库结构](#repository-layout)
- 📝 [引用](#citation)
- 📄 [许可证](#license)
- 📧 [联系方式](#contact)

<h2 id="updates">🔥 动态</h2>

- `[2026 年 7 月 31 日]` 在 [arXiv](https://arxiv.org/abs/2607.27703) 发布 SpatialCLI 论文。
- `[2026 年 7 月 30 日]` 发布 [SpatialCLI 代码](https://github.com/IANNXANG/SpatialCLI)、[SpatialCLI-8B](https://huggingface.co/ZYT-MFM/SpatialCLI-8B) 和 [SpatialCLI-Data](https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data)。

<h2 id="overview">📖 项目简介</h2>

视觉语言模型能够理解指令并组织任务层面的推理，但在定位、分割、度量深度和姿态等任务中，往往难以捕捉精确的视觉细节。专家视觉模型能够提供更强的局部感知证据，却无法自主判断何时需要某项能力，也无法将多种能力组合为任务级答案。

<p align="center">
  <img src="assets/readme/spatialcli_intro.png" alt="通用视觉语言模型与使用 SpatialCLI 工具增强后的模型对比" width="100%"/>
</p>
<p align="center"><em>通用视觉语言模型推理与空间工具增强推理的对比。</em></p>

**SpatialCLI** 通过三阶段的 **Call-Learn-Internalize（调用—学习—内化）** 框架弥合这一能力差距：

1. **Call——推理时空间工具增强。** 将定位、分割、深度和姿态专家视觉模型封装为可调用工具。
2. **Learn——智能体微调。** 使用冷启动 SFT 和智能体强化学习，提升工具规划、选择和结果利用能力。
3. **Internalize——轨迹引导的能力内化。** 将成功的工具调用轨迹转化为基于证据的监督信号，使模型在保留工具使用能力的同时，获得更强的无工具直接空间推理能力。

<p align="center">
  <img src="assets/readme/spatialcli_method.png" alt="SpatialCLI 调用—学习—内化框架" width="100%"/>
</p>
<p align="center"><em>SpatialCLI 的调用—学习—内化框架。</em></p>

我们还提出了 **SpatialCLI-Bench**：一个包含 516 个样本、每题六个选项的组合感知推理基准，覆盖定位、分割、深度和姿态能力。SpatialCLI-8B 在 SpatialCLI-Bench 上的**工具增强准确率达到 91.3%**，**无工具准确率达到 72.7%**。在 MindCube 上，SpatialCLI 将 Qwen3-VL-8B-Instruct 从 **29.3%** 提升到**工具增强模式下的 84.6%**，并在能力内化后保持**无工具模式下的 73.8%**。

<h2 id="installation">⚙️ 安装</h2>

### 克隆仓库

```bash
git clone --recurse-submodules https://github.com/IANNXANG/SpatialCLI.git
cd SpatialCLI
```

如果克隆仓库时没有拉取子模块，请运行：

```bash
git submodule update --init --recursive
```

下文的模型与数据下载命令均假定已经完成仓库克隆，并且命令是在 SpatialCLI 仓库根目录中运行。

### 安装评测框架

需要 Python 3.10 或更高版本。

```bash
python -m pip install -e .
```

请在兼容 CUDA 的环境中安装 `vllm`，以便通过 OpenAI 兼容端点提供 SpatialCLI-8B 服务。

<h2 id="spatial-tools">🧰 空间工具</h2>

SpatialCLI 提供四个稳定的模型侧工具：

| 能力 | 工具名称 | 默认端点 |
| --- | --- | --- |
| 定位 | `query_locate` | `http://127.0.0.1:9028/v1/grounding/locate` |
| 分割 | `query_segment` | `http://127.0.0.1:9079/v1/segment` |
| 度量深度 | `query_depth` | `http://127.0.0.1:9059/v1/depth/metric-points` |
| 物体/相机姿态 | `query_pose` | `http://127.0.0.1:9099/v1/pose` |

公开评测套件包含以下七个基准键：

- `SpatialCLI-Bench`
- `DA-2K`
- `MindCube`
- `MMSI-Bench-Motion-Cam`
- `MMSI-Bench-Pos-Cam-Cam`
- `BOPASK-Trajectory`
- `BOPASK-Object-Rearrangement`

专家后端、GPU 分配和服务细节请参阅 [`tool_servers/README.md`](tool_servers/README.md)。

<h2 id="model-and-data">🗂️ 模型与数据</h2>

| 资源 | 链接 | 本地路径 |
| --- | --- | --- |
| SpatialCLI-8B | [Hugging Face](https://huggingface.co/ZYT-MFM/SpatialCLI-8B) | `models/SpatialCLI-8B/` |
| SpatialCLI 数据 | [Hugging Face](https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data) | `data/` |

安装 Hugging Face Hub CLI 并下载发布模型：

```bash
python -m pip install -U huggingface_hub

hf download ZYT-MFM/SpatialCLI-8B \
  --local-dir models/SpatialCLI-8B
```

下载评测数据、训练数据和共享视觉资源：

```bash
hf download ZYT-MFM/SpatialCLI-Data \
  assets/ eval/ train/ \
  --repo-type dataset \
  --local-dir data
```

显式指定数据子目录可以保留仓库内的 [`data/README.md`](data/README.md)。所有数据路径均相对于仓库根目录，因此请在仓库根目录运行上述命令。

<h2 id="specialist-models">👁️ 专家模型</h2>

空间工具服务使用以下第三方专家模型权重。模型权重不保存在 Git 中，请从 Hugging Face 下载，并严格放置到下表所示路径。

| 后端 | Hugging Face 仓库 | 必需的本地路径 | 访问/许可证说明 |
| --- | --- | --- | --- |
| LocateAnything | [nvidia/LocateAnything-3B](https://huggingface.co/nvidia/LocateAnything-3B) | `models/specialist_model/locateanything/` | NVIDIA 非商业模型许可证 |
| GroundingDINO | [ShilongLiu/GroundingDINO](https://huggingface.co/ShilongLiu/GroundingDINO) | `models/specialist_model/GroundingDINO/weights/groundingdino_swinb_cogcoor.pth` | 请检查上游权重条款 |
| GroundingDINO 文本编码器 | [google-bert/bert-base-uncased](https://huggingface.co/google-bert/bert-base-uncased) | `models/specialist_model/GroundingDINO/bert-base-uncased/` | Apache-2.0 |
| SAM 3 | [facebook/sam3](https://huggingface.co/facebook/sam3) | `models/specialist_model/sam3/sam3.pt` | 受限模型；需申请访问并接受 Meta 条款 |
| Depth Anything 3 | [depth-anything/DA3NESTED-GIANT-LARGE-1.1](https://huggingface.co/depth-anything/DA3NESTED-GIANT-LARGE-1.1) | `models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/` | CC BY-NC 4.0 |
| VGGT | [facebook/VGGT-1B](https://huggingface.co/facebook/VGGT-1B) | `models/specialist_model/vggt/model.pt` | CC BY-NC 4.0 |
| Orient Anything V2 | [Viglong/OriAnyV2_ckpt](https://huggingface.co/Viglong/OriAnyV2_ckpt) | `models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt` | CC BY 4.0 |

下载或使用前，请阅读并接受每个上游模型的许可证与访问条款。特别地，SAM 3 必须先在其 Hugging Face 页面申请并获得访问权限，之后才能登录并下载。

请在 SpatialCLI 仓库根目录运行以下命令：

```bash
python -m pip install -U huggingface_hub
hf auth login

mkdir -p \
  models/specialist_model/GroundingDINO/weights \
  models/specialist_model/sam3 \
  models/specialist_model/vggt \
  models/specialist_model/orientation_v2

hf download nvidia/LocateAnything-3B \
  --local-dir models/specialist_model/locateanything

hf download ShilongLiu/GroundingDINO \
  groundingdino_swinb_cogcoor.pth \
  --local-dir models/specialist_model/GroundingDINO/weights

hf download google-bert/bert-base-uncased \
  config.json model.safetensors tokenizer.json tokenizer_config.json vocab.txt \
  --local-dir models/specialist_model/GroundingDINO/bert-base-uncased

hf download facebook/sam3 \
  sam3.pt \
  --local-dir models/specialist_model/sam3

hf download depth-anything/DA3NESTED-GIANT-LARGE-1.1 \
  --local-dir models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1

hf download facebook/VGGT-1B \
  model.pt \
  --local-dir models/specialist_model/vggt

ORIENT_CKPT="$(hf download Viglong/OriAnyV2_ckpt \
  demo_ckpts/rotmod_realrotaug_best.pt)"
cp "$ORIENT_CKPT" \
  models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt
```

下载完成后，权重目录应如下所示：

```text
models/specialist_model/
├── GroundingDINO/
│   ├── bert-base-uncased/
│   └── weights/groundingdino_swinb_cogcoor.pth
├── depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/
├── locateanything/
├── orientation_v2/rotmod_realrotaug_best.pt
├── sam3/sam3.pt
└── vggt/model.pt
```

模型专项说明请参阅 [`models/README.md`](models/README.md)，服务依赖和 GPU 分配请参阅 [`tool_servers/README.md`](tool_servers/README.md)。

<h2 id="evaluation">📊 评测</h2>

### 快速开始：工具增强评测

默认发布流程使用三个终端。

**终端 1——在 GPU 2 上启动 SpatialCLI-8B 服务：**

```bash
bash scripts/vllm.sh
```

**终端 2——在 GPU 0 和 1 上启动四个空间工具服务：**

```bash
bash tool_servers/start_servers.sh
```

**终端 3——运行包含七个基准的工具评测套件：**

```bash
bash scripts/run_tool_suite.sh
```

模型服务监听 `http://127.0.0.1:8920/v1`。评测输出写入 `outputs/tool_suite/SpatialCLI-8B/`，并默认支持断点续跑。

如需在全部七个基准上运行无工具评测：

```bash
bash scripts/run_direct.sh
```

### 能力内化指数评测

CII 套件用于评估模型对定位、分割、深度、物体姿态和相机姿态工具输出的直接模仿能力。其 1,000 个验证样本独立于上述七个基准键。

```bash
python -m pip install -r cii_eval/requirements.txt
python -m cii_eval.evaluate
```

完整评测与重新计分流程请参阅 [`cii_eval/README.md`](cii_eval/README.md)。

<h2 id="training">⚡ 训练</h2>

SpatialCLI 的训练基于固定版本的 [`IANNXANG/verl-SpatialCLI`](https://github.com/IANNXANG/verl-SpatialCLI) 子模块。发布的强化学习配置需要以下文件：

```text
data/train/RL/SpatialCLI-Train_train.6350.parquet
data/train/RL/SpatialCLI-Bench_eval.516.parquet
models/Qwen3-VL-8B-Instruct/
```

准备好基座模型和数据后，可使用以下命令启动八卡训练：

```bash
bash scripts/Qwen3-VL-8B-Instruct-RL-SpatialCLITrain.sh
```

脚本会将检查点与日志写入 `outputs/train/`。如果在不同集群上运行，请在启动前调整 GPU 数量、批大小、序列长度、rollout 并行度和 offloading 设置。

<h2 id="repository-layout">📁 仓库结构</h2>

```text
agent_framework/   ReAct 循环、工具客户端、基准适配器和评分器
assets/readme/     从 SpatialCLI 论文复用的图片
cii_eval/          能力内化指数评测与指标
data/              发布的训练/评测数据与共享视觉资源
models/            SpatialCLI、基座模型和专家模型
scripts/           评测、服务、训练、数据划分构建和重新计分入口
tests/             框架与评分回归测试
tool_servers/      定位、分割、深度和姿态服务
train/verl/        SpatialCLI 训练使用的固定版本 verl 分支
```

<h2 id="citation">📝 引用</h2>

```bibtex
@article{zhou2026spatialcli,
  title={SpatialCLI: Learning to Reason With Spatial Tools, Then Without Them},
  author={Zhou, Yang and Huang, Zixuan and Li, Sunzhu and Yang, Zhuo and Zhang, Chen and Chen, Shunian and Yan, Caijun and Xu, Jianyao and Liu, Shunyu and Fu, Weijie and others},
  journal={arXiv preprint arXiv:2607.27703},
  year={2026}
}
```

<h2 id="license">📄 许可证</h2>

本仓库的第一方源代码采用 [MIT License](LICENSE) 发布。第三方源代码、模型权重、数据集和其他资源仍受其原始许可证与使用条款约束。

## 致谢

SpatialCLI 基于 [verl](https://github.com/volcengine/verl) 构建，并集成了用于定位、分割、深度和姿态估计的开源专家模型。请遵守所有第三方代码与模型权重的原始许可证和使用条款。

<h2 id="contact">📧 联系方式</h2>

如对论文或代码有任何问题，请联系 [Yang Zhou](mailto:imzhouyang@zju.edu.cn)。
