# Data

## Download

The SpatialCLI data release is hosted on Hugging Face:

<https://huggingface.co/datasets/ZYT-MFM/SpatialCLI-Data>

Install the Hugging Face Hub CLI, then run the download command from the repository root:

```bash
python -m pip install -U huggingface_hub

# Required only when the dataset asks you to sign in or request access.
hf auth login

hf download ZYT-MFM/SpatialCLI-Data \
  assets/ eval/ train/ \
  --repo-type dataset \
  --local-dir data
```

Downloading the three directories explicitly preserves this local README and places the files directly under
`data/assets/`, `data/eval/`, and `data/train/`.

## Layout

```text
assets/       Shared images, masks, and depth maps
eval/         Benchmark JSONL files and CII validation Parquet files
train/RL/     RL training/evaluation Parquet files and manifest
```

All paths embedded in JSONL and Parquet records are relative to the repository root. Run data consumers from
the repository root or resolve these paths against it. Training and evaluation files intentionally share the
single `data/assets/` pool.
