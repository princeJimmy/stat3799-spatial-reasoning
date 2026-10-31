#!/usr/bin/env python3
"""Freeze answer-free new count questions and prepare eight-frame visual inputs.

Selection is by question text and SHA256 only, before image downloads. Missing
assets never cause question replacement. No VLM/API credential code is imported.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import threading

from PIL import Image, ImageDraw, ImageOps
import fetch_sample

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/keyframe20"
SEED = "gpt4scene-keyframe20-2026-10-23-v1"
ANNOTATION = ROOT / "data/annotation/scanqa_val.json"
PUBLISHED = ROOT / "data/annotation/selected_images_mark_3D_val_32.json"
DIRECTORY = ROOT / "results/protocol_revision_v2/metadata_sources/images_2D_zip_members.json"
DIRECTORY_AUDIT = DIRECTORY.with_name("images_2D_directory_audit.json")
ALLOWED_BASES = (fetch_sample.SOURCE, "https://hf-mirror.com/datasets/alexzyqi/GPT4Scene-All")


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def source_info(path):
    return {"path": str(path.resolve()), "sha256": sha(path.read_bytes()), "bytes": path.stat().st_size}


def image_info(path):
    with Image.open(path) as image:
        image.load()
        dimensions = [image.width, image.height]
    return {**source_info(path), "dimensions": dimensions}


def prior_experiment_scenes(root=ROOT):
    """Only actual experiment artifacts, not the full published dataset index."""
    paths = sorted(p for p in (root / "results").rglob("*.json")
                   if p.name in {"case.json", "prepared.json", "plan.json", "comparison.json", "analysis.json"}
                   and "keyframe20" not in p.parts)
    scenes, sources = set(), []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        found = set(re.findall(r"scene[0-9]{4}_[0-9]{2}", text))
        if found:
            scenes.update(found)
            sources.append({**source_info(path), "scenes": sorted(found)})
    # Explicit historical anchors remain excluded even if an old artifact moves.
    scenes.update({"scene0011_00", "scene0251_00", "scene0353_00"})
    return sorted(scenes), sources


def rank(*parts):
    return sha(canonical([SEED, *parts]))


def choose_cases(annotations, published, excluded, scene_count=10, per_scene=2):
    groups = {}
    for index, row in enumerate(annotations):
        # Deliberately read only question identifiers/text. Never inspect answers
        # or the dataset's obj_id field, even when filtering or breaking ties.
        scene, prompt, qid = row["scene_id"], row["prompt"], row["qid"]
        if scene in excluded or scene not in published or not re.match(r"^how many\b", prompt, re.I):
            continue
        groups.setdefault(scene, []).append({"scene_id": scene, "qid": qid, "prompt": prompt,
                                            "annotation_index": index, "dataset_question_index": index})
    eligible = [scene for scene, rows in groups.items() if len(rows) >= per_scene]
    chosen_scenes = sorted(eligible, key=lambda scene: (rank("scene", scene), scene))[:scene_count]
    if len(chosen_scenes) != scene_count:
        raise ValueError("Insufficient new scenes with enough text-matched count questions")
    cases = []
    for scene in chosen_scenes:
        rows = sorted(groups[scene], key=lambda row: (rank("question", scene, row["qid"], row["prompt"]), row["qid"]))[:per_scene]
        for row in rows:
            cases.append({"case_id": f"Q{len(cases) + 1:02d}", "sample_id": f"scanqa:val:{scene}:{row['qid']}",
                          "dataset": "scanqa", "split": "val", **row})
    return cases, {"matching_questions": sum(map(len, groups.values())), "matching_scenes": len(groups),
                   "eligible_scenes_with_two_questions": len(eligible)}


def choose_frames(paths):
    frames = [path for path in paths if path.startswith("data/images_2D/")]
    if len(frames) < 8:
        raise ValueError("Published scene has fewer than eight marked frames")
    indices = [round(i * (len(frames) - 1) / 7) for i in range(8)]
    selected = [frames[i] for i in indices]
    if len(set(selected)) != 8 or len({Path(p).stem for p in selected}) != 8:
        raise ValueError("Repeated published frame paths/labels")
    if any(Path(p).is_absolute() or ".." in Path(p).parts for p in selected):
        raise ValueError("Unsafe published path")
    return selected, indices, len(frames)


def freeze_selection(out=OUT):
    target = out / "selection.json"
    if target.exists():
        selected = json.loads(target.read_text())
        for record in selected["sources"]:
            if sha(Path(record["path"]).read_bytes()) != record["sha256"]:
                raise ValueError("Frozen selection source changed")
        return selected
    excluded, prior_sources = prior_experiment_scenes()
    annotations, published = json.loads(ANNOTATION.read_text()), json.loads(PUBLISHED.read_text())
    cases, counts = choose_cases(annotations, published, excluded)
    scenes = {}
    for case in cases:
        scene = case["scene_id"]
        if scene not in scenes:
            paths, indices, count = choose_frames(published[scene])
            scenes[scene] = {"selected_original_paths": paths, "frame_indices": indices,
                             "published_frame_count": count, "frame_ids": [Path(p).stem for p in paths]}
    selected = {"experiment": "keyframe20", "frozen_at": now(), "seed": SEED,
                "selection": {"question_rule": "case-insensitive ^how many\\b, from ScanQA val question text only",
                              "ranking": "SHA256 of compact canonical JSON [seed, scene/question, identifiers, prompt]",
                              "scene_count": 10, "questions_per_scene": 2,
                              "excluded_prior_scenes": excluded, "candidate_counts": counts,
                              "answers_used_for_selection": False, "obj_id_used_for_selection": False,
                              "missing_asset_policy": "preserve selected case and report error; never replace",
                              "frame_rule": "8 uniform indices round(i*(N-1)/7) in author's published frame order"},
                "sources": [source_info(ANNOTATION), source_info(PUBLISHED)],
                "prior_experiment_sources": prior_sources, "cases": cases, "scenes": scenes}
    write_json(target, selected)
    return selected


def montage(paths, destination):
    image = Image.new("RGB", (1024, 556), "white")
    draw = ImageDraw.Draw(image)
    for i, path in enumerate(paths):
        with Image.open(path) as original:
            fitted = ImageOps.contain(original.convert("RGB"), (256, 256), Image.Resampling.LANCZOS)
        x, y = (i % 4) * 256, (i // 4) * 278
        draw.text((x + 5, y + 4), f"Frame {path.stem}", fill="black")
        image.paste(fitted, (x + (256 - fitted.width) // 2, y + 22 + (256 - fitted.height) // 2))
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, quality=95)
    return image_info(destination)


class ConcurrentBudget(fetch_sample.Budget):
    """Reserve all concurrent ranges in advance, including failed attempts."""
    def __init__(self, request_limit, total_limit):
        super().__init__(request_limit, total_limit)
        self.reserved = 0
        self.lock = threading.Lock()

    def reserve(self, length):
        with self.lock:
            if length <= 0 or length > self.request_limit or self.reserved + length > self.total_limit:
                raise fetch_sample.FetchError("Strict cumulative requested-byte cap exceeded")
            self.reserved += length


def prepare(out=OUT, source_base=ALLOWED_BASES[0], max_total_mib=100, workers=4):
    selection = freeze_selection(out)
    manifest_path = out / "inference_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        validate_manifest(manifest)
        print(json.dumps({"status": "reused_frozen_manifest", "sha256": sha(manifest_path.read_bytes())}))
        return manifest
    # This audited public directory was downloaded in the earlier metadata audit;
    # reuse avoids another ~6.7 MB transfer. Member extraction still validates
    # the local ZIP header, decompressed size, CRC32, JPEG and per-file SHA256.
    entries = json.loads(DIRECTORY.read_text())
    by_name = {e["name"].removeprefix("./").removeprefix("data/"): e for e in entries}
    wanted = sorted({path for scene in selection["scenes"].values() for path in scene["selected_original_paths"]})
    budget = ConcurrentBudget(4 * 1024 * 1024, max_total_mib * 1024 * 1024)
    report = {"started_at": now(), "status": "running", "source_base": source_base,
              "selection_sha256": sha((out / "selection.json").read_bytes()),
              "limits": {"total_requested_bytes": budget.total_limit, "per_request_bytes": budget.request_limit},
              "directory_cache": source_info(DIRECTORY), "directory_audit": json.loads(DIRECTORY_AUDIT.read_text()),
              "files": [], "failures": [], "credentials_used": False, "full_archive_downloaded": False}
    # Preserve past failed transfer cost when rerunning the exact frozen set.
    previous_reports = sorted(out.glob("fetch_report_*.json"))
    previous_reserved = sum(json.loads(p.read_text()).get("requested_bytes", 0) for p in previous_reports)
    if previous_reserved >= budget.total_limit:
        raise ValueError("Cumulative asset transfer cap already exhausted")
    budget.reserved = previous_reserved

    def fetch_one(path):
        member = path.removeprefix("data/")
        entry = by_name.get(member)
        if entry is None:
            raise fetch_sample.FetchError("Frozen selected path missing from cached ZIP directory")
        destination = ROOT / path
        reused = False
        if destination.is_file():
            raw = destination.read_bytes()
            try:
                info = fetch_sample.validate(raw, entry)
                reused = True
            except fetch_sample.FetchError:
                raw = fetch_sample.RangeArchive("images_2D", budget, source_base).extract(entry)
                info = fetch_sample.validate(raw, entry)
        else:
            raw = fetch_sample.RangeArchive("images_2D", budget, source_base).extract(entry)
            info = fetch_sample.validate(raw, entry)
        if not reused:
            destination.parent.mkdir(parents=True, exist_ok=True)
            temp = destination.with_name(destination.name + ".part")
            temp.write_bytes(raw)
            temp.replace(destination)
        return {"published_path": path, "reused": reused, "archive_member": entry["name"],
                **info, "path": str(destination.resolve()), "dimensions": [info["width"], info["height"]]}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_one, path): path for path in wanted}
        for future in as_completed(futures):
            path = futures[future]
            try:
                report["files"].append(future.result())
                print(f"Verified {path}", flush=True)
            except Exception as error:
                report["failures"].append({"published_path": path, "error_class": type(error).__name__,
                                            "error": str(error) if isinstance(error, fetch_sample.FetchError) else "local validation error"})
                print(f"FAILED {path}: {type(error).__name__}", flush=True)
    report.update(finished_at=now(), status="failed" if report["failures"] else "success",
                  transfer_bytes=budget.received, requested_bytes=budget.reserved - previous_reserved,
                  cumulative_requested_bytes=budget.reserved, request_count=len(budget.requests),
                  range_requests=budget.requests)
    report["files"].sort(key=lambda info: info["published_path"])
    fetch_report_path = out / f"fetch_report_{len(previous_reports) + 1:02d}.json"
    write_json(fetch_report_path, report)
    if report["failures"]:
        raise ValueError(f"{len(report['failures'])} fixed images unavailable; cases preserved, see {fetch_report_path}")
    found = {item["published_path"]: item for item in report["files"]}
    scenes = {}
    for scene_id, selected in selection["scenes"].items():
        frames = [{"frame_id": Path(path).stem, **image_info(ROOT / path),
                   "published_path": path, "crc32": found[path]["crc32"]}
                  for path in selected["selected_original_paths"]]
        scenes[scene_id] = {"frames": frames, "montage": montage([Path(item["path"]) for item in frames], out / "assets" / scene_id / "frames_256.jpg"),
                            "frame_selection": {k: selected[k] for k in ("frame_indices", "published_frame_count")}}
    manifest = {"schema_version": "keyframe20_inputs_v1", "experiment": "keyframe20", "frozen_at": now(),
                "cases": selection["cases"], "scenes": scenes, "selection": selection["selection"],
                "sources": selection["sources"], "selection_file": source_info(out / "selection.json"),
                "asset_fetch_report": source_info(fetch_report_path),
                "montage_protocol": "Same existing 4x2 layout; tile256; header22; aspect-preserving LANCZOS; JPEG95. Original full frames retained unresized.",
                "reference_answers_present": False, "obj_id_present": False,
                "input_summary": {"questions": len(selection["cases"]), "scenes": len(scenes), "original_frames": len(wanted),
                                  "original_image_bytes": sum(info["bytes"] for info in report["files"]),
                                  "montage_bytes": sum(scene["montage"]["bytes"] for scene in scenes.values()),
                                  "downloaded_bytes_this_attempt": budget.received,
                                  "cumulative_requested_bytes": budget.reserved}}
    validate_manifest(manifest)
    write_json(manifest_path, manifest)
    write_json(out / "input_hashes.json", {"inference_manifest_sha256": sha(manifest_path.read_bytes()),
                                          "selection_sha256": sha((out / "selection.json").read_bytes())})
    print(json.dumps({"status": "prepared", **manifest["input_summary"], "manifest_sha256": sha(manifest_path.read_bytes())}))
    return manifest


def validate_manifest(manifest):
    if len(manifest["cases"]) != 20 or len(manifest["scenes"]) < 8:
        raise ValueError("Expected 20 cases across at least 8 scenes")
    if set(manifest["selection"]["excluded_prior_scenes"]) & set(manifest["scenes"]):
        raise ValueError("Prior experiment scene leaked into new sample")
    forbidden = {"answer", "answers", "ref_captions", "obj_id", "references"}
    def walk(value):
        if isinstance(value, dict):
            if forbidden.intersection(value):
                raise ValueError("Forbidden reference/target-object field in inference manifest")
            for item in value.values(): walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
    walk(manifest)
    if len({case["sample_id"] for case in manifest["cases"]}) != 20:
        raise ValueError("Duplicate cases")
    for scene in manifest["scenes"].values():
        if len(scene["frames"]) != 8 or len({f["frame_id"] for f in scene["frames"]}) != 8:
            raise ValueError("Expected eight unique frame labels")
        for info in [*scene["frames"], scene["montage"]]:
            checked = image_info(Path(info["path"]))
            if any(checked[key] != info[key] for key in ("sha256", "bytes", "dimensions")):
                raise ValueError("Frozen image changed")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("select", "prepare", "validate"))
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--source-base", choices=ALLOWED_BASES, default=ALLOWED_BASES[0])
    parser.add_argument("--max-total-mib", type=int, default=100)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    args = parser.parse_args()
    if not 1 <= args.max_total_mib <= 100:
        parser.error("Asset transfer cap must be 1–100 MiB")
    if args.action == "select":
        result = freeze_selection(args.output)
        print(json.dumps({"status": "frozen", "questions": len(result["cases"]), "scenes": len(result["scenes"]),
                          "excluded": result["selection"]["excluded_prior_scenes"]}))
    elif args.action == "prepare":
        prepare(args.output, args.source_base, args.max_total_mib, args.workers)
    else:
        manifest = json.loads((args.output / "inference_manifest.json").read_text())
        validate_manifest(manifest)
        print(json.dumps({"status": "valid", "questions": len(manifest["cases"]), "scenes": len(manifest["scenes"])}))


if __name__ == "__main__":
    main()
