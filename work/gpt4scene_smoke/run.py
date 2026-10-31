#!/usr/bin/env python3
"""Small GPT4Scene prepared-data smoke test; preparation never calls an API.

Examples (from this directory):
  python3 run.py prepare
  python3 run.py infer --provider qwen --dry-run
  python3 run.py infer --provider qwen

Set DASHSCOPE_API_KEY (Qwen), OPENAI_API_KEY (OpenAI), or GEMINI_API_KEY
(Gemini) locally, or fill in this directory's .env.local file. If it does not
exist, .env is used instead. --env-file selects a specific file. Environment
variables override file values. VLM_API_KEY overrides the provider-specific key.
Inference sends ONE request, has no automatic retries, and reuses matching results.
This evaluates a single prepared scene, not the paper's complete benchmark.
"""

import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import unicodedata
from urllib.parse import quote, urlsplit

from PIL import Image, ImageDraw, ImageOps
import requests


ROOT = Path(__file__).resolve().parent
SCORING_VERSION = "strict_nfkc_casefold_number_article_v1"
PROMPT_VERSION = "prepared_global_local_short_answer_v1"
NUMBER_WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
CONFIG_KEYS = {"DASHSCOPE_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
               "VLM_API_KEY", "VLM_MODEL", "VLM_API_URL"}


def load_config(path=None):
    """Read literal KEY=VALUE config without shell expansion or secret output."""
    values = {}
    path = Path(path) if path is not None else (
        ROOT / ".env.local" if (ROOT / ".env.local").is_file() else ROOT / ".env"
    )
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            name, sep, value = line.partition("=")
            name, value = name.strip(), value.strip()
            if not sep or name not in CONFIG_KEYS:
                raise ValueError(f"Unsupported configuration entry at line {number}")
            if value[:1] in {"'", '"'}:
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError(f"Unclosed configuration quote at line {number}")
                value = value[1:-1]
            values[name] = value
    for name in CONFIG_KEYS:
        if os.environ.get(name):
            values[name] = os.environ[name]
    return values


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_answer(value):
    """Explicit, symmetric short-answer normalization; no substring matching."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).casefold().strip()
    text = text.strip(" \t\n\r.,!?;:\"'`")
    text = " ".join(text.split())
    text = re.sub(r"^(?:a|an|the)\s+", "", text)
    text = re.sub(r"\b(?:[0-9]|1[0-9]|20)\b", lambda m: NUMBER_WORDS[int(m[0])], text)
    return text


def score_answer(prediction, references):
    pred = normalize_answer(prediction)
    refs = sorted({normalize_answer(r) for r in references if normalize_answer(r)})
    return {"pred_normalized": pred, "ref_normalized": refs,
            "normalized_em": int(bool(pred) and pred in refs),
            "scoring_version": SCORING_VERSION}


def select_frames(paths, count):
    if not 1 <= count <= len(paths):
        raise ValueError("Frame count must be between 1 and the available frame count")
    indices = [0] if count == 1 else [round(i * (len(paths) - 1) / (count - 1)) for i in range(count)]
    return [paths[i] for i in indices]


def file_info(path):
    with Image.open(path) as img:
        img.verify()
    with Image.open(path) as img:
        dimensions = list(img.size)
    return {"path": str(Path(path).resolve()), "dimensions": dimensions,
            "bytes": Path(path).stat().st_size,
            "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def prepare(args):
    annotation = ROOT / "data/annotation" / (args.dataset + "_val.json")
    manifest = read_json(ROOT / "data/annotation/selected_images_mark_3D_val_32.json")
    matches = [a for a in read_json(annotation)
               if a["scene_id"] == args.scene and a["qid"] == args.qid]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching question")
    case = dict(matches[0], dataset=args.dataset, split="val")
    case["sample_id"] = f"{args.dataset}:val:{args.scene}:{args.qid}"
    paths = manifest[args.scene]
    frame_paths = select_frames(paths[1:], args.frames)
    originals = [ROOT / p for p in [paths[0], *frame_paths]]
    missing = [str(p) for p in originals if not p.is_file()]
    if missing:
        raise FileNotFoundError("Download selected images first: " + ", ".join(missing))
    sources = [file_info(p) for p in originals]
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    columns = min(4, args.frames)
    rows = math.ceil(args.frames / columns)
    cell = args.frame_size
    header = 22
    mosaic = Image.new("RGB", (columns * cell, rows * (cell + header)), "white")
    draw = ImageDraw.Draw(mosaic)
    for i, rel in enumerate(frame_paths):
        with Image.open(ROOT / rel) as img:
            fitted = ImageOps.contain(img.convert("RGB"), (cell, cell), Image.Resampling.LANCZOS)
        x, y = (i % columns) * cell, (i // columns) * (cell + header)
        draw.text((x + 5, y + 4), f"Frame {Path(rel).stem}", fill="black")
        mosaic.paste(fitted, (x + (cell - fitted.width) // 2, y + header + (cell - fitted.height) // 2))
    mosaic_path = output / "frames.jpg"
    mosaic.save(mosaic_path, quality=95)
    with Image.open(originals[0]) as img:
        bev = img.convert("RGB")
        bev.thumbnail((args.bev_size, args.bev_size), Image.Resampling.LANCZOS)
    bev_path = output / "bev.jpg"
    bev.save(bev_path, quality=95)
    preview = Image.new("RGB", (mosaic.width + bev.width + 12, max(mosaic.height, bev.height + header)), "white")
    preview.paste(mosaic, (0, 0))
    preview.paste(bev, (mosaic.width + 12, header))
    ImageDraw.Draw(preview).text((mosaic.width + 16, 4), "BEV", fill="black")
    preview.save(output / "preview.jpg", quality=95)
    record = {"sample_id": case["sample_id"], "prompt_version": PROMPT_VERSION,
              "frame_count": args.frames, "frame_size": cell, "bev_max_size": args.bev_size,
              "selected_original_paths": [paths[0], *frame_paths], "original_images": sources,
              "api_images": {"frames": file_info(mosaic_path), "bev": file_info(bev_path)},
              "scope": "preprocessed-images single-question smoke test; API not called"}
    write_json(output / "case.json", case)
    write_json(output / "prepared.json", record)
    print(json.dumps({"status": "prepared", "sample_id": case["sample_id"],
                      "frame_count": args.frames, "output": str(output),
                      "api_called": False}, ensure_ascii=False))


def image_base64(path):
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def make_request(case, prepared, provider, model, condition, max_tokens):
    images = [prepared["api_images"]["frames"]["path"]]
    description = "The first image is a grid of local views of one indoor scene."
    if condition == "frames_bev":
        images.append(prepared["api_images"]["bev"]["path"])
        description += " The second image is the top-down BEV of the same scene. Object IDs refer to the same objects across views and BEV."
    else:
        description += " Object IDs refer to the same objects across local views."
    prompt = description + " Answer the question with only a short English word or phrase. Do not answer using an object ID.\nQuestion: " + case["prompt"]
    if provider == "gemini":
        parts = [{"text": prompt}] + [{"inlineData": {"mimeType": "image/jpeg", "data": image_base64(p)}} for p in images]
        payload = {"contents": [{"role": "user", "parts": parts}],
                   "generationConfig": {"maxOutputTokens": max_tokens}}
    else:
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_base64(p)}} for p in images]
        payload = {"model": model, "messages": [{"role": "user", "content": content}]}
        if provider == "qwen":
            payload.update(max_tokens=max_tokens, enable_thinking=False)
        else:
            payload["max_completion_tokens"] = max_tokens
    # Only images, question, and fixed instructions enter the request. No GT fields.
    return payload, images


def parse_response(provider, body):
    if provider == "gemini":
        candidate = body.get("candidates", [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        answer = "".join(p.get("text", "") for p in parts if not p.get("thought", False))
        finish = candidate.get("finishReason")
        return answer, body.get("usageMetadata", {}), body.get("responseId"), finish
    choice = body.get("choices", [{}])[0]
    content = choice.get("message", {}).get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if p.get("type") == "text")
    return content or "", body.get("usage", {}), body.get("id"), choice.get("finish_reason")


def infer(args):
    output = Path(args.output).resolve()
    case, prepared = read_json(output / "case.json"), read_json(output / "prepared.json")
    config = load_config(args.env_file)
    model = args.model or config.get("VLM_MODEL")
    if not model:
        raise ValueError("Specify --model or VLM_MODEL; no paid model is chosen implicitly")
    endpoint = args.endpoint or config.get("VLM_API_URL")
    if args.provider == "gemini" and not endpoint:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{quote(model, safe='-._')}:generateContent"
    if not endpoint:
        raise ValueError("Specify the full --endpoint or VLM_API_URL for the selected region")
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or any(c in endpoint for c in "<> "):
        raise ValueError("API endpoint must be an HTTPS URL without credentials, query, or fragment")
    payload, images = make_request(case, prepared, args.provider, model, args.condition, args.max_tokens)
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    if len(serialized) > 18 * 1024 * 1024:
        raise ValueError("Request exceeds the 18 MiB local guard; reduce image dimensions")
    fingerprint = hashlib.sha256((endpoint + "\n" + args.provider + "\n" + case["sample_id"] + "\n" + args.condition + "\n").encode() + serialized).hexdigest()
    info = {"sample_id": case["sample_id"], "provider": args.provider, "model": model,
            "condition": args.condition, "endpoint": endpoint, "image_count": len(images),
            "request_bytes": len(serialized), "cache_key": fingerprint,
            "prompt_version": PROMPT_VERSION, "reference_answers_in_request": False,
            "api_called": False}
    write_json(output / f"request_info_{args.provider}_{args.condition}.json", info)
    if args.dry_run:
        write_json(output / f"request_{args.provider}_{args.condition}.json", payload)
        print(json.dumps(dict(info, status="request_prepared_only"), ensure_ascii=False))
        return
    results = output / "predictions.jsonl"
    if results.exists():
        for line in results.read_text().splitlines():
            saved = json.loads(line)
            if saved.get("cache_key") == fingerprint and saved.get("status") == "ok":
                print(json.dumps({"status": "cached", "pred": saved["pred"], "cache_key": fingerprint}))
                return
    key_name = {"qwen": "DASHSCOPE_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}[args.provider]
    key = config.get("VLM_API_KEY") or config.get(key_name)
    if not key or key.startswith(("YOUR_", "<")):
        write_json(output / "run_status.json", dict(info, status="blocked_missing_api_key", required_env=key_name))
        raise ValueError(f"Set {key_name} or VLM_API_KEY locally. API was not called.")
    headers = {"Content-Type": "application/json"}
    headers["x-goog-api-key" if args.provider == "gemini" else "Authorization"] = key if args.provider == "gemini" else "Bearer " + key
    started = time.monotonic()
    # No retries: uncertain failures should not silently create duplicate charges.
    response = requests.post(endpoint, headers=headers, data=serialized, timeout=(15, 120), allow_redirects=False)
    elapsed = time.monotonic() - started
    result = dict(info, api_called=True, elapsed_seconds=round(elapsed, 3),
                  dataset=case["dataset"], split="val", scene_id=case["scene_id"], qid=case["qid"],
                  prompt=case["prompt"], ref_captions=case["ref_captions"], image_paths=images)
    if response.status_code != 200:
        result.update(status="http_error", http_status=response.status_code, pred="", normalized_em=0)
        try:
            error_body = response.json()
        except ValueError:
            error_body = {}
        error = error_body.get("error", error_body)
        if isinstance(error, dict):
            # Retain useful service diagnostics without raw bodies or credentials.
            result["api_error"] = {
                name: str(error[name]).replace(key, "[REDACTED]")[:600]
                for name in ["code", "type", "message"] if error.get(name) is not None
            }
        result["request_id"] = response.headers.get("x-request-id") or response.headers.get("x-dashscope-request-id")
    else:
        body = response.json()
        pred, usage, response_id, finish = parse_response(args.provider, body)
        valid = bool(pred.strip()) and finish not in ["length", "MAX_TOKENS"]
        result.update(status="ok" if valid else "invalid_or_truncated_response", pred=pred,
                      usage=usage, response_id=response_id, finish_reason=finish,
                      returned_model=body.get("model", body.get("modelVersion")))
        result.update(score_answer(pred, case["ref_captions"]))
        if not valid:
            result["normalized_em"] = 0
    with results.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")
    write_json(output / "run_status.json", result)
    print(json.dumps({k: result.get(k) for k in ["status", "pred", "normalized_em", "usage", "elapsed_seconds", "http_status", "api_error"]}, ensure_ascii=False))
    if result["status"] != "ok":
        raise RuntimeError("API did not return a complete usable answer; see run_status.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="Verify actual images and build mosaic; no API call")
    prep.add_argument("--dataset", choices=["scanqa", "sqa3d"], default="scanqa")
    prep.add_argument("--scene", default="scene0011_00")
    prep.add_argument("--qid", type=int, default=0)
    prep.add_argument("--frames", type=int, default=8)
    prep.add_argument("--frame-size", type=int, default=256)
    prep.add_argument("--bev-size", type=int, default=768)
    prep.add_argument("--output", default=str(ROOT / "results/scanqa_scene0011_00_q0"))
    prep.set_defaults(func=prepare)
    call = commands.add_parser("infer", help="One real API request, or --dry-run to prepare only")
    call.add_argument("--provider", choices=["qwen", "openai", "gemini"], required=True)
    call.add_argument("--model")
    call.add_argument("--endpoint")
    call.add_argument("--env-file", help="Local KEY=VALUE config; defaults to .env.local, then .env; never executed as shell code")
    call.add_argument("--condition", choices=["frames", "frames_bev"], default="frames_bev")
    call.add_argument("--max-tokens", type=int, default=256)
    call.add_argument("--dry-run", action="store_true")
    call.add_argument("--output", default=str(ROOT / "results/scanqa_scene0011_00_q0"))
    call.set_defaults(func=infer)
    args = parser.parse_args()
    if any(getattr(args, k, 1) < 1 for k in ["frame_size", "bev_size", "max_tokens"]):
        parser.error("Image dimensions and token limit must be positive")
    args.func(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, FileNotFoundError, RuntimeError, requests.RequestException) as error:
        # Never print response bodies or request headers, which may contain secrets.
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(2)
