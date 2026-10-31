# CII evaluation

This package measures how accurately a model directly imitates the structured output of the four spatial
tools. The bundled validation split contains 1,000 samples: 200 each for localization, segmentation, metric
depth, object pose, and camera pose.

## Install

From the repository root:

```bash
python -m pip install -r cii_eval/requirements.txt
```

## Run

Start the repository's vLLM server at `http://127.0.0.1:8920/v1`, then run:

```bash
bash scripts/vllm.sh
python -m cii_eval.evaluate
```

The evaluator reads `data/eval/cii/` and writes timestamped runs below `outputs/cii_eval/`. Image paths in
the Parquet files and saved predictions remain repository-relative; they are resolved to local `file://` URLs
only when requests are sent.

Useful options:

```bash
# One sample from each capability
python -m cii_eval.evaluate --limit-per-dataset 1

# Custom endpoint and output directory
python -m cii_eval.evaluate \
  --base-url http://127.0.0.1:8000/v1 \
  --output-dir outputs/cii_eval/my-run \
  --concurrency 96
```

The defaults use 256 concurrent requests, temperature 0.0, up to 512 output tokens for all capabilities
except segmentation, and up to 4,096 tokens for segmentation. Reusing an output directory resumes completed
samples unless `--no-resume` is supplied.

Each run contains `run_config.json`, `predictions.jsonl`, and `summary.json`. To reparse and rescore saved
responses without rerunning inference:

```bash
python -m cii_eval.rescore outputs/cii_eval/my-run
```

See `data/eval/cii/manifest.json` for the validation file inventory.
