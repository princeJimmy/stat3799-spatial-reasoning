<h1 align="center">SpatialCLI: Learning to Reason With Spatial Tools, Then Without Them</h1>

<p align="center">
  <strong>Call spatial tools. Learn to use them. Internalize their capabilities.</strong>
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> | <a href="README_CN.md">简体中文</a>
</p>

<div align="center">
<a href="https://arxiv.org/abs/2607.27703"><img src="https://img.shields.io/badge/Paper-arXiv-red.svg?style=for-the-badge&logo=arxiv&logoColor=white" alt="Paper"></a>
<a href="https://huggingface.co/ZYT-MFM/SpatialCLI-8B"><img src="https://img.shields.io/badge/Model-Hugging_Face-yellow.svg?style=for-the-badge&logo=huggingface&logoColor=%23FFD21E" alt="Model"></a>
<a href="https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data"><img src="https://img.shields.io/badge/Dataset-Hugging_Face-yellow.svg?style=for-the-badge&logo=huggingface&logoColor=%23FFD21E" alt="Dataset"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge" alt="MIT License"></a>
</div>

## 🧭 Contents

- 🔥 [Updates](#updates)
- 📖 [Overview](#overview)
- ⚙️ [Installation](#installation)
- 🧰 [Spatial Tools](#spatial-tools)
- 🗂️ [Model and Data](#model-and-data)
- 👁️ [Specialist Models](#specialist-models)
- 📊 [Evaluation](#evaluation)
- ⚡ [Training](#training)
- 📁 [Repository Layout](#repository-layout)
- 📝 [Citation](#citation)
- 📄 [License](#license)
- 📧 [Contact](#contact)

<h2 id="updates">🔥 Updates</h2>

- `[Jul 31, 2026]` Released the SpatialCLI paper on [arXiv](https://arxiv.org/abs/2607.27703).
- `[Jul 30, 2026]` Released the [SpatialCLI code](https://github.com/IANNXANG/SpatialCLI), [SpatialCLI-8B](https://huggingface.co/ZYT-MFM/SpatialCLI-8B), and [SpatialCLI-Data](https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data).

<h2 id="overview">📖 Overview</h2>

Vision-language models can understand instructions and organize task-level reasoning, but they often miss the precise visual details needed for localization, segmentation, metric depth, and pose. Specialist vision models provide stronger local perceptual evidence, yet they cannot decide when a capability is needed or compose multiple capabilities into a task-level answer.

<p align="center">
  <img src="assets/readme/spatialcli_intro.png" alt="A comparison between a general VLM and a general VLM augmented with SpatialCLI tools" width="100%"/>
</p>
<p align="center"><em>General VLM reasoning versus spatial-tool-augmented reasoning.</em></p>

**SpatialCLI** bridges this capability mismatch through a three-stage **Call-Learn-Internalize** framework:

1. **Call - Inference-Time Spatial Tool Augmentation.** Expose specialist vision models for localization, segmentation, depth, and pose as callable tools.
2. **Learn - Agentic Fine-Tuning.** Use Cold-Start SFT and agentic RL to improve tool planning, selection, and result utilization.
3. **Internalize - Trajectory-Guided Capability Internalization.** Convert successful tool-use trajectories into evidence-grounded supervision so the model can preserve tool use while acquiring stronger direct, tool-free spatial reasoning.

<p align="center">
  <img src="assets/readme/spatialcli_method.png" alt="SpatialCLI Call-Learn-Internalize framework" width="100%"/>
</p>
<p align="center"><em>The SpatialCLI Call-Learn-Internalize framework.</em></p>

We also introduce **SpatialCLI-Bench**, a 516-example six-choice benchmark for compositional perceptual reasoning across localization, segmentation, depth, and pose. SpatialCLI-8B reaches **91.3% with tools** and **72.7% without tools** on SpatialCLI-Bench. On MindCube, it improves Qwen3-VL-8B-Instruct from **29.3%** to **84.6% with tools**, while retaining **73.8% without tools** after capability internalization.

<h2 id="installation">⚙️ Installation</h2>

### Clone the repository

```bash
git clone --recurse-submodules https://github.com/IANNXANG/SpatialCLI.git
cd SpatialCLI
```

If the repository was cloned without submodules:

```bash
git submodule update --init --recursive
```

The model and data download commands in the following sections assume that the repository has already been cloned and that they are run from the SpatialCLI repository root.

### Install the evaluation framework

Python 3.10 or later is required.

```bash
python -m pip install -e .
```

Install `vllm` in a CUDA-compatible environment to serve SpatialCLI-8B through an OpenAI-compatible endpoint.

<h2 id="spatial-tools">🧰 Spatial Tools</h2>

SpatialCLI exposes four stable model-facing tools:

| Capability | Tool name | Default endpoint |
| --- | --- | --- |
| Localization | `query_locate` | `http://127.0.0.1:9028/v1/grounding/locate` |
| Segmentation | `query_segment` | `http://127.0.0.1:9079/v1/segment` |
| Metric depth | `query_depth` | `http://127.0.0.1:9059/v1/depth/metric-points` |
| Object/camera pose | `query_pose` | `http://127.0.0.1:9099/v1/pose` |

The public evaluation suite contains seven benchmark keys:

- `SpatialCLI-Bench`
- `DA-2K`
- `MindCube`
- `MMSI-Bench-Motion-Cam`
- `MMSI-Bench-Pos-Cam-Cam`
- `BOPASK-Trajectory`
- `BOPASK-Object-Rearrangement`

See [`tool_servers/README.md`](tool_servers/README.md) for specialist backends, GPU placement, and server details.

<h2 id="model-and-data">🗂️ Model and Data</h2>

| Resource | Link | Local path |
| --- | --- | --- |
| SpatialCLI-8B | [Hugging Face](https://huggingface.co/ZYT-MFM/SpatialCLI-8B) | `models/SpatialCLI-8B/` |
| SpatialCLI data | [Hugging Face](https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data) | `data/` |

Install the Hugging Face Hub CLI and download the released model:

```bash
python -m pip install -U huggingface_hub

hf download ZYT-MFM/SpatialCLI-8B \
  --local-dir models/SpatialCLI-8B
```

Download the evaluation, training, and shared visual assets:

```bash
hf download ZYT-MFM/SpatialCLI-Data \
  assets/ eval/ train/ \
  --repo-type dataset \
  --local-dir data
```

The explicit dataset subdirectories preserve [`data/README.md`](data/README.md). All data paths are relative to the repository root, so run the provided commands from that root.

<h2 id="specialist-models">👁️ Specialist Models</h2>

The spatial tool servers use the following third-party specialist models. Model weights are not stored in Git; download them from Hugging Face and place them at the exact paths below.

| Backend | Hugging Face repository | Required local path | Access/license note |
| --- | --- | --- | --- |
| LocateAnything | [nvidia/LocateAnything-3B](https://huggingface.co/nvidia/LocateAnything-3B) | `models/specialist_model/locateanything/` | NVIDIA non-commercial model license |
| GroundingDINO | [ShilongLiu/GroundingDINO](https://huggingface.co/ShilongLiu/GroundingDINO) | `models/specialist_model/GroundingDINO/weights/groundingdino_swinb_cogcoor.pth` | Check the upstream checkpoint terms |
| GroundingDINO text encoder | [google-bert/bert-base-uncased](https://huggingface.co/google-bert/bert-base-uncased) | `models/specialist_model/GroundingDINO/bert-base-uncased/` | Apache-2.0 |
| SAM 3 | [facebook/sam3](https://huggingface.co/facebook/sam3) | `models/specialist_model/sam3/sam3.pt` | Gated; request access and accept Meta's terms |
| Depth Anything 3 | [depth-anything/DA3NESTED-GIANT-LARGE-1.1](https://huggingface.co/depth-anything/DA3NESTED-GIANT-LARGE-1.1) | `models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/` | CC BY-NC 4.0 |
| VGGT | [facebook/VGGT-1B](https://huggingface.co/facebook/VGGT-1B) | `models/specialist_model/vggt/model.pt` | CC BY-NC 4.0 |
| Orient Anything V2 | [Viglong/OriAnyV2_ckpt](https://huggingface.co/Viglong/OriAnyV2_ckpt) | `models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt` | CC BY 4.0 |

Review and accept each upstream model's license and access terms before downloading or using it. In particular, SAM 3 requires approval on its Hugging Face page before authentication and download.

Run the following commands from the SpatialCLI repository root:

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

After downloading, the checkpoint layout should be:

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

See [`models/README.md`](models/README.md) for model-specific notes and [`tool_servers/README.md`](tool_servers/README.md) for server dependencies and GPU placement.

<h2 id="evaluation">📊 Evaluation</h2>

### Quick start: tool-augmented evaluation

The default release workflow uses three terminals.

**Terminal 1 - serve SpatialCLI-8B on GPU 2:**

```bash
bash scripts/vllm.sh
```

**Terminal 2 - start the four spatial tool services on GPUs 0 and 1:**

```bash
bash tool_servers/start_servers.sh
```

**Terminal 3 - run the seven-benchmark tool suite:**

```bash
bash scripts/run_tool_suite.sh
```

The model server listens at `http://127.0.0.1:8920/v1`. Evaluation outputs are written to `outputs/tool_suite/SpatialCLI-8B/` and resume by default.

To run all seven benchmarks without tools:

```bash
bash scripts/run_direct.sh
```

### Capability Internalization Index evaluation

The CII suite evaluates direct imitation of localization, segmentation, depth, object-pose, and camera-pose tool outputs. Its 1,000 validation examples are separate from the seven benchmark keys above.

```bash
python -m pip install -r cii_eval/requirements.txt
python -m cii_eval.evaluate
```

See [`cii_eval/README.md`](cii_eval/README.md) for the full evaluation and rescoring workflow.

<h2 id="training">⚡ Training</h2>

SpatialCLI training is built on the pinned [`IANNXANG/verl-SpatialCLI`](https://github.com/IANNXANG/verl-SpatialCLI) submodule. The released RL configuration expects:

```text
data/train/RL/SpatialCLI-Train_train.6350.parquet
data/train/RL/SpatialCLI-Bench_eval.516.parquet
models/Qwen3-VL-8B-Instruct/
```

After preparing the base model and data, launch the eight-GPU training recipe with:

```bash
bash scripts/Qwen3-VL-8B-Instruct-RL-SpatialCLITrain.sh
```

The script writes checkpoints and logs below `outputs/train/`. Adjust the GPU count, batch sizes, sequence lengths, rollout parallelism, and offloading settings before launching on a different cluster.

<h2 id="repository-layout">📁 Repository Layout</h2>

```text
agent_framework/   ReAct loop, tool clients, benchmark adapters, and scorers
assets/readme/     Figures reused from the SpatialCLI paper
cii_eval/          Capability Internalization Index evaluation and metrics
data/              Released training/evaluation data and shared visual assets
models/            SpatialCLI, base-model, and specialist models
scripts/           Evaluation, serving, training, split-building, and rescoring entrypoints
tests/             Framework and scoring regression tests
tool_servers/      Localization, segmentation, depth, and pose services
train/verl/        Pinned SpatialCLI training fork of verl
```

<h2 id="citation">📝 Citation</h2>

```bibtex
@article{zhou2026spatialcli,
  title={SpatialCLI: Learning to Reason With Spatial Tools, Then Without Them},
  author={Zhou, Yang and Huang, Zixuan and Li, Sunzhu and Yang, Zhuo and Zhang, Chen and Chen, Shunian and Yan, Caijun and Xu, Jianyao and Liu, Shunyu and Fu, Weijie and others},
  journal={arXiv preprint arXiv:2607.27703},
  year={2026}
}
```

<h2 id="license">📄 License</h2>

The first-party source code in this repository is released under the [MIT License](LICENSE). Third-party source code, model checkpoints, datasets, and other assets remain subject to their original licenses and terms.

## Acknowledgements

SpatialCLI builds on [verl](https://github.com/volcengine/verl) and integrates open-source specialist models for localization, segmentation, depth, and pose. Please follow the original licenses and usage terms of all third-party code and models.

<h2 id="contact">📧 Contact</h2>

For questions about the paper or code, please contact [Yang Zhou](mailto:imzhouyang@zju.edu.cn).
