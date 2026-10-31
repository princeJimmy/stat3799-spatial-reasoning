#!/usr/bin/env python3
"""Freeze genuinely new, answer-free count inputs for evidence integration.

Does not alter the previous experiment or its module globals. Selection is
frozen before downloads; missing assets never trigger case replacement.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import re

import fetch_sample
import keyframe_assets as shared

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/evidence_integration20"
SEED = "evidence-integration20-2026-10-24-v1"
OLD_MANIFEST = ROOT / "results/keyframe20/inference_manifest.json"
ALLOWED_BASES = shared.ALLOWED_BASES


def rank(*parts):
    return shared.sha(shared.canonical([SEED, *parts]))


def choose_cases(annotations, published, excluded, scene_count=10, per_scene=2):
    groups = {}
    for index, row in enumerate(annotations):
        # These are the only dataset fields inspected. In particular neither
        # reference captions nor target-object IDs influence selection.
        scene, prompt, qid = row["scene_id"], row["prompt"], row["qid"]
        if scene in excluded or scene not in published or not re.match(r"^how many\b", prompt, re.I):
            continue
        groups.setdefault(scene, []).append({"scene_id": scene, "qid": qid, "prompt": prompt,
                                             "annotation_index": index, "dataset_question_index": index})
    eligible = [scene for scene, rows in groups.items() if len(rows) >= per_scene]
    scenes = sorted(eligible, key=lambda scene: (rank("scene", scene), scene))[:scene_count]
    if len(scenes) != scene_count:
        raise ValueError("Insufficient fresh scenes with enough count questions")
    cases = []
    for scene in scenes:
        rows = sorted(groups[scene], key=lambda row: (rank("question", scene, row["qid"], row["prompt"]), row["qid"]))[:per_scene]
        for row in rows:
            cases.append({"case_id": f"Q{len(cases)+1:02d}", "sample_id": f"scanqa:val:{scene}:{row['qid']}",
                          "dataset": "scanqa", "split": "val", **row})
    return cases, {"matching_questions": sum(map(len, groups.values())), "matching_scenes": len(groups),
                   "eligible_scenes_with_two_questions": len(eligible)}


def freeze_selection(out=OUT):
    target = out / "selection.json"
    if target.exists():
        selected = json.loads(target.read_text())
        if selected["seed"] != SEED or selected["experiment"] != "evidence_integration20":
            raise ValueError("Unexpected frozen selection identity")
        for record in [*selected["sources"], *selected["prior_experiment_sources"]]:
            if shared.sha(Path(record["path"]).read_bytes()) != record["sha256"]:
                raise ValueError("Frozen selection source changed")
        return selected
    old = json.loads(OLD_MANIFEST.read_text())
    # Explicitly include the previous experiment's scene keys, which the older
    # generic historical scanner deliberately omits.
    excluded, prior_sources = shared.prior_experiment_scenes()
    excluded = sorted(set(excluded) | set(old["scenes"]) | {"scene0011_00", "scene0251_00", "scene0353_00"})
    prior_sources.append({**shared.source_info(OLD_MANIFEST), "scenes": sorted(old["scenes"])})
    annotations = json.loads(shared.ANNOTATION.read_text())
    published = json.loads(shared.PUBLISHED.read_text())
    cases, counts = choose_cases(annotations, published, excluded)
    scenes = {}
    for case in cases:
        scene = case["scene_id"]
        if scene not in scenes:
            paths, indices, count = shared.choose_frames(published[scene])
            scenes[scene] = {"selected_original_paths": paths, "frame_indices": indices,
                             "published_frame_count": count, "frame_ids": [Path(p).stem for p in paths]}
    selected = {"experiment": "evidence_integration20", "frozen_at": shared.now(), "seed": SEED,
                "selection": {"question_rule": "case-insensitive ^how many\\b, from ScanQA val question text only",
                              "ranking": "SHA256 of compact canonical JSON [seed, scene/question, identifiers, prompt]",
                              "scene_count": 10, "questions_per_scene": 2,
                              "excluded_prior_scenes": excluded, "candidate_counts": counts,
                              "answers_used_for_selection": False, "obj_id_used_for_selection": False,
                              "missing_asset_policy": "preserve selected case and report error; never replace",
                              "frame_rule": "8 uniform indices round(i*(N-1)/7) in author's published frame order"},
                "sources": [shared.source_info(shared.ANNOTATION), shared.source_info(shared.PUBLISHED)],
                "prior_experiment_sources": prior_sources, "cases": cases, "scenes": scenes}
    shared.write_json(target, selected)
    return selected


def prepare(out=OUT, source_base=ALLOWED_BASES[0], max_total_mib=100, workers=4):
    if source_base not in ALLOWED_BASES or not 1 <= max_total_mib <= 100:
        raise ValueError("Unsupported source or asset-transfer cap")
    selection = freeze_selection(out)
    manifest_path = out / "inference_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        validate_manifest(manifest)
        print(json.dumps({"status": "reused_frozen_manifest", "sha256": shared.sha(manifest_path.read_bytes())}))
        return manifest
    entries = json.loads(shared.DIRECTORY.read_text())
    by_name = {e["name"].removeprefix("./").removeprefix("data/"): e for e in entries}
    wanted = sorted({path for scene in selection["scenes"].values() for path in scene["selected_original_paths"]})
    budget = shared.ConcurrentBudget(4 * 1024 * 1024, max_total_mib * 1024 * 1024)
    previous_reports = sorted(out.glob("fetch_report_*.json"))
    previous_reserved = sum(json.loads(p.read_text()).get("requested_bytes", 0) for p in previous_reports)
    if previous_reserved >= budget.total_limit:
        raise ValueError("Cumulative asset transfer cap exhausted")
    budget.reserved = previous_reserved
    report = {"started_at": shared.now(), "status": "running", "source_base": source_base,
              "selection_sha256": shared.sha((out / "selection.json").read_bytes()),
              "limits": {"total_requested_bytes": budget.total_limit, "per_request_bytes": budget.request_limit},
              "directory_cache": shared.source_info(shared.DIRECTORY),
              "directory_audit": json.loads(shared.DIRECTORY_AUDIT.read_text()), "files": [], "failures": [],
              "credentials_used": False, "full_archive_downloaded": False}

    def fetch_one(path):
        entry = by_name.get(path.removeprefix("data/"))
        if entry is None:
            raise fetch_sample.FetchError("Frozen path missing from cached ZIP directory")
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
    report.update(finished_at=shared.now(), status="failed" if report["failures"] else "success",
                  transfer_bytes=budget.received, requested_bytes=budget.reserved-previous_reserved,
                  cumulative_requested_bytes=budget.reserved, request_count=len(budget.requests),
                  range_requests=budget.requests)
    report["files"].sort(key=lambda info: info["published_path"])
    fetch_report_path = out / f"fetch_report_{len(previous_reports)+1:02d}.json"
    shared.write_json(fetch_report_path, report)
    if report["failures"]:
        raise ValueError(f"{len(report['failures'])} fixed images unavailable; preserve cases, see {fetch_report_path}")
    found = {item["published_path"]: item for item in report["files"]}
    scenes = {}
    for scene_id, selected in selection["scenes"].items():
        frames = [{"frame_id": Path(path).stem, **shared.image_info(ROOT / path),
                   "published_path": path, "crc32": found[path]["crc32"]}
                  for path in selected["selected_original_paths"]]
        scenes[scene_id] = {"frames": frames,
                            "montage": shared.montage([Path(item["path"]) for item in frames], out / "assets" / scene_id / "frames_256.jpg"),
                            "frame_selection": {k: selected[k] for k in ("frame_indices", "published_frame_count")}}
    manifest = {"schema_version": "evidence_integration20_inputs_v1", "experiment": "evidence_integration20",
                "frozen_at": shared.now(), "cases": selection["cases"], "scenes": scenes,
                "selection": selection["selection"], "sources": selection["sources"],
                "selection_file": shared.source_info(out / "selection.json"),
                "asset_fetch_report": shared.source_info(fetch_report_path),
                "montage_protocol": "Same existing 4x2 layout; tile256; header22; aspect-preserving LANCZOS; JPEG95. Original full frames retained unresized.",
                "reference_answers_present": False, "obj_id_present": False,
                "input_summary": {"questions": len(selection["cases"]), "scenes": len(scenes), "original_frames": len(wanted),
                                  "original_image_bytes": sum(info["bytes"] for info in report["files"]),
                                  "montage_bytes": sum(scene["montage"]["bytes"] for scene in scenes.values()),
                                  "downloaded_bytes_this_attempt": budget.received,
                                  "cumulative_requested_bytes": budget.reserved}}
    validate_manifest(manifest)
    shared.write_json(manifest_path, manifest)
    shared.write_json(out / "input_hashes.json", {"inference_manifest_sha256": shared.sha(manifest_path.read_bytes()),
                                               "selection_sha256": shared.sha((out / "selection.json").read_bytes())})
    print(json.dumps({"status": "prepared", **manifest["input_summary"], "manifest_sha256": shared.sha(manifest_path.read_bytes())}))
    return manifest


def validate_manifest(manifest):
    shared.validate_manifest(manifest)
    if manifest["experiment"] != "evidence_integration20" or len(manifest["scenes"]) != 10:
        raise ValueError("Unexpected experiment or scene count")
    scenes = [case["scene_id"] for case in manifest["cases"]]
    if set(scenes) != set(manifest["scenes"]) or any(scenes.count(scene) != 2 for scene in set(scenes)):
        raise ValueError("Expected exactly two cases per scene")
    if [case["case_id"] for case in manifest["cases"]] != [f"Q{i:02d}" for i in range(1, 21)]:
        raise ValueError("Unexpected case sequence")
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
        selected = freeze_selection(args.output)
        print(json.dumps({"status": "frozen", "questions": len(selected["cases"]), "scenes": len(selected["scenes"]),
                          "excluded_prior_scenes": selected["selection"]["excluded_prior_scenes"],
                          "selected_scenes": list(selected["scenes"])}))
    elif args.action == "prepare":
        prepare(args.output, args.source_base, args.max_total_mib, args.workers)
    else:
        manifest = json.loads((args.output / "inference_manifest.json").read_text())
        validate_manifest(manifest)
        print(json.dumps({"status": "valid", **manifest["input_summary"]}))


if __name__ == "__main__":
    main()
