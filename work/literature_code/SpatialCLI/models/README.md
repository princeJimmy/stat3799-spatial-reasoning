# Model Checkpoints

Model weights are not stored in Git. This directory only keeps the expected runtime layout and download instructions.
Run all commands below from the SpatialCLI repository root.

## Directory layout

```text
models/
├── SpatialCLI-8B/
└── specialist_model/
    ├── GroundingDINO/
    │   ├── bert-base-uncased/
    │   └── weights/groundingdino_swinb_cogcoor.pth
    ├── depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/
    ├── locateanything/
    ├── orientation_v2/rotmod_realrotaug_best.pt
    ├── sam3/sam3.pt
    └── vggt/model.pt
```

Install the Hugging Face Hub CLI first. Authenticate when downloading gated or access-controlled repositories.

```bash
python -m pip install -U huggingface_hub
hf auth login
```

## SpatialCLI-8B

- Download page: [ZYT-MFM/SpatialCLI-8B](https://huggingface.co/ZYT-MFM/SpatialCLI-8B)
- Required path: `models/SpatialCLI-8B/`

```bash
hf download ZYT-MFM/SpatialCLI-8B \
  --local-dir models/SpatialCLI-8B
```

## Specialist models

Review and accept each upstream model's license and access terms before downloading or using it.

| Backend | Official download page | Required local path | Access/license note |
| --- | --- | --- | --- |
| LocateAnything | [nvidia/LocateAnything-3B](https://huggingface.co/nvidia/LocateAnything-3B) | `models/specialist_model/locateanything/` | NVIDIA non-commercial model license |
| GroundingDINO | [ShilongLiu/GroundingDINO](https://huggingface.co/ShilongLiu/GroundingDINO) | `models/specialist_model/GroundingDINO/weights/groundingdino_swinb_cogcoor.pth` | Check upstream checkpoint terms |
| GroundingDINO text encoder | [google-bert/bert-base-uncased](https://huggingface.co/google-bert/bert-base-uncased) | `models/specialist_model/GroundingDINO/bert-base-uncased/` | Apache-2.0 |
| SAM 3 | [facebook/sam3](https://huggingface.co/facebook/sam3) | `models/specialist_model/sam3/sam3.pt` | Gated; request access and accept Meta terms |
| Depth Anything 3 | [depth-anything/DA3NESTED-GIANT-LARGE-1.1](https://huggingface.co/depth-anything/DA3NESTED-GIANT-LARGE-1.1) | `models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/` | CC BY-NC 4.0 |
| VGGT | [facebook/VGGT-1B](https://huggingface.co/facebook/VGGT-1B) | `models/specialist_model/vggt/model.pt` | Original checkpoint is non-commercial |
| Orient Anything V2 | [Viglong/OriAnyV2_ckpt](https://huggingface.co/Viglong/OriAnyV2_ckpt) | `models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt` | Check upstream model terms |

### LocateAnything

```bash
hf download nvidia/LocateAnything-3B \
  --local-dir models/specialist_model/locateanything
```

### GroundingDINO and BERT text encoder

```bash
mkdir -p models/specialist_model/GroundingDINO/weights

hf download ShilongLiu/GroundingDINO \
  groundingdino_swinb_cogcoor.pth \
  --local-dir models/specialist_model/GroundingDINO/weights

hf download google-bert/bert-base-uncased \
  config.json model.safetensors tokenizer.json tokenizer_config.json vocab.txt \
  --local-dir models/specialist_model/GroundingDINO/bert-base-uncased
```

The GroundingDINO CUDA extension is environment-specific and must be built locally:

```bash
python -m pip install --no-build-isolation -e tool_servers/third_party/GroundingDINO
```

### SAM 3

The SAM 3 repository is gated. Request access on its download page and authenticate before running:

```bash
mkdir -p models/specialist_model/sam3

hf download facebook/sam3 sam3.pt \
  --local-dir models/specialist_model/sam3
```

### Depth Anything 3

```bash
hf download depth-anything/DA3NESTED-GIANT-LARGE-1.1 \
  --local-dir models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1
```

### VGGT

```bash
mkdir -p models/specialist_model/vggt

hf download facebook/VGGT-1B model.pt \
  --local-dir models/specialist_model/vggt
```

### Orient Anything V2

The upstream checkpoint is stored below `demo_ckpts/`, while SpatialCLI expects it directly below `orientation_v2/`.

```bash
mkdir -p models/specialist_model/orientation_v2

hf download Viglong/OriAnyV2_ckpt \
  demo_ckpts/rotmod_realrotaug_best.pt \
  --local-dir models/specialist_model/orientation_v2

mv models/specialist_model/orientation_v2/demo_ckpts/rotmod_realrotaug_best.pt \
  models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt
rmdir models/specialist_model/orientation_v2/demo_ckpts
```

Downloaded weights and generated model files remain ignored by Git. Do not commit them to this repository.
