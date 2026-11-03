#!/usr/bin/env python3
"""Freeze answer-free inputs for the fresh40 independent validation.

`select` reads only question text/IDs and the published frame index (no
reference answers, no obj_id, no network) and writes selection.json. It is meant
to be committed BEFORE any image download or inference, so the sample is fixed
in git history. `prepare` downloads only the frozen frames (HTTP range reads,
cumulative cap) and builds the same 4x2 montage as earlier rounds.

Paths in selection.json are relative to this directory so the frozen file can
be verified on any machine.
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
EXPERIMENT = "fresh_validation40"
OUT = ROOT / "results" / EXPERIMENT
SEED = "fresh-validation40-2026-10-31-v1"
SCENE_COUNT, PER_SCENE = 20, 2
QUESTIONS = SCENE_COUNT * PER_SCENE
PRIOR_MANIFESTS = ("results/keyframe20/inference_manifest.json",
                   "results/evidence_integration20/inference_manifest.json")
ALLOWED_BASES = shared.ALLOWED_BASES


def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def source_info(path):
    path = ROOT / path if not Path(path).is_absolute() else Path(path)
    return {"path": rel(path), "sha256": shared.sha(path.read_bytes()), "bytes": path.stat().st_size}


def rank(*parts):
    return shared.sha(shared.canonical([SEED, *parts]))


def excluded_scenes():
    scenes, sources = shared.prior_experiment_scenes()
    scenes = set(scenes)
    for manifest in PRIOR_MANIFESTS:
        found = json.loads((ROOT / manifest).read_text())["scenes"]
        scenes |= set(found)
        sources.append({**source_info(manifest), "scenes": sorted(found)})
    sources = [{**s, "path": rel(s["path"]) if Path(s["path"]).is_absolute() else s["path"]} for s in sources]
    return sorted(scenes), sources


def choose_cases(annotations, published, excluded, scene_count=SCENE_COUNT, per_scene=PER_SCENE):
    groups = {}
    for index, row in enumerate(annotations):
        # Only question identifiers and text are inspected; never answers/obj_id.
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
        rows = sorted(groups[scene], key=lambda r: (rank("question", scene, r["qid"], r["prompt"]), r["qid"]))[:per_scene]
        for row in rows:
            cases.append({"case_id": f"Q{len(cases)+1:02d}", "sample_id": f"scanqa:val:{scene}:{row['qid']}",
                          "dataset": "scanqa", "split": "val", **row})
    return cases, {"matching_questions": sum(map(len, groups.values())), "matching_scenes": len(groups),
                   "eligible_scenes_with_two_questions": len(eligible)}


def freeze_selection(out=OUT):
    target = out / "selection.json"
    if target.exists():
        selected = json.loads(target.read_text())
        if selected["seed"] != SEED or selected["experiment"] != EXPERIMENT:
            raise ValueError("Unexpected frozen selection identity")
        for record in selected["sources"]:
            if shared.sha((ROOT / record["path"]).read_bytes()) != record["sha256"]:
                raise ValueError("Frozen selection source changed: " + record["path"])
        return selected
    excluded, prior_sources = excluded_scenes()
    annotations = json.loads(shared.ANNOTATION.read_text())
    published = json.loads(shared.PUBLISHED.read_text())
    cases, counts = choose_cases(annotations, published, set(excluded))
    scenes = {}
    for case in cases:
        scene = case["scene_id"]
        if scene not in scenes:
            paths, indices, count = shared.choose_frames(published[scene])
            scenes[scene] = {"selected_original_paths": paths, "frame_indices": indices,
                             "published_frame_count": count, "frame_ids": [Path(p).stem for p in paths]}
    selected = {"experiment": EXPERIMENT, "frozen_at": shared.now(), "seed": SEED,
                "selection": {"question_rule": "case-insensitive ^how many\\b, from ScanQA val question text only",
                              "ranking": "SHA256 of compact canonical JSON [seed, scene/question, identifiers, prompt]",
                              "scene_count": SCENE_COUNT, "questions_per_scene": PER_SCENE,
                              "excluded_prior_scenes": excluded, "candidate_counts": counts,
                              "answers_used_for_selection": False, "obj_id_used_for_selection": False,
                              "missing_asset_policy": "preserve selected case and report error; never replace",
                              "frame_rule": "8 uniform indices round(i*(N-1)/7) in author's published frame order"},
                "sources": [source_info(shared.ANNOTATION), source_info(shared.PUBLISHED),
                            source_info(shared.DIRECTORY), source_info(shared.DIRECTORY_AUDIT)],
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
    wanted = sorted({p for scene in selection["scenes"].values() for p in scene["selected_original_paths"]})
    budget = shared.ConcurrentBudget(4 * 1024 * 1024, max_total_mib * 1024 * 1024)
    previous_reports = sorted(out.glob("fetch_report_*.json"))
    previous_reserved = sum(json.loads(p.read_text()).get("requested_bytes", 0) for p in previous_reports)
    if previous_reserved >= budget.total_limit:
        raise ValueError("Cumulative asset transfer cap exhausted")
    budget.reserved = previous_reserved
    report = {"started_at": shared.now(), "status": "running", "source_base": source_base,
              "selection_sha256": shared.sha((out / "selection.json").read_bytes()),
              "limits": {"total_requested_bytes": budget.total_limit, "per_request_bytes": budget.request_limit},
              "files": [], "failures": [], "credentials_used": False, "full_archive_downloaded": False}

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
        return {"published_path": path, "reused": reused, "archive_member": entry["name"], **info,
                "path": str(destination.resolve()), "dimensions": [info["width"], info["height"]]}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_one, p): p for p in wanted}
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
                  transfer_bytes=budget.received, requested_bytes=budget.reserved - previous_reserved,
                  cumulative_requested_bytes=budget.reserved, request_count=len(budget.requests))
    report["files"].sort(key=lambda info: info["published_path"])
    fetch_report_path = out / f"fetch_report_{len(previous_reports)+1:02d}.json"
    shared.write_json(fetch_report_path, report)
    if report["failures"]:
        raise ValueError(f"{len(report['failures'])} fixed images unavailable; cases preserved, see {fetch_report_path}")
    found = {item["published_path"]: item for item in report["files"]}
    scenes = {}
    for scene_id, selected in selection["scenes"].items():
        frames = [{"frame_id": Path(p).stem, **shared.image_info(ROOT / p), "published_path": p,
                   "crc32": found[p]["crc32"]} for p in selected["selected_original_paths"]]
        scenes[scene_id] = {"frames": frames,
                            "montage": shared.montage([Path(f["path"]) for f in frames], out / "assets" / scene_id / "frames_256.jpg"),
                            "frame_selection": {k: selected[k] for k in ("frame_indices", "published_frame_count")}}
    manifest = {"schema_version": "fresh_validation40_inputs_v1", "experiment": EXPERIMENT,
                "frozen_at": shared.now(), "cases": selection["cases"], "scenes": scenes,
                "selection": selection["selection"], "sources": selection["sources"],
                "selection_file": source_info(out / "selection.json"),
                "asset_fetch_report": source_info(fetch_report_path),
                "montage_protocol": "Same existing 4x2 layout; tile256; header22; aspect-preserving LANCZOS; JPEG95. Original full frames retained unresized.",
                "reference_answers_present": False, "obj_id_present": False,
                "input_summary": {"questions": len(selection["cases"]), "scenes": len(scenes), "original_frames": len(wanted),
                                  "original_image_bytes": sum(i["bytes"] for i in report["files"]),
                                  "downloaded_bytes_this_attempt": budget.received,
                                  "cumulative_requested_bytes": budget.reserved}}
    validate_manifest(manifest)
    shared.write_json(manifest_path, manifest)
    shared.write_json(out / "input_hashes.json", {"inference_manifest_sha256": shared.sha(manifest_path.read_bytes()),
                                               "selection_sha256": shared.sha((out / "selection.json").read_bytes())})
    print(json.dumps({"status": "prepared", **manifest["input_summary"]}))
    return manifest


def validate_manifest(manifest, check_images=True):
    if manifest["experiment"] != EXPERIMENT or len(manifest["scenes"]) != SCENE_COUNT:
        raise ValueError("Unexpected experiment or scene count")
    cases = manifest["cases"]
    if [c["case_id"] for c in cases] != [f"Q{i:02d}" for i in range(1, QUESTIONS + 1)]:
        raise ValueError("Unexpected case sequence")
    if len({c["sample_id"] for c in cases}) != QUESTIONS:
        raise ValueError("Duplicate cases")
    scenes = [c["scene_id"] for c in cases]
    if set(scenes) != set(manifest["scenes"]) or any(scenes.count(s) != PER_SCENE for s in set(scenes)):
        raise ValueError("Expected exactly two cases per scene")
    if set(manifest["selection"]["excluded_prior_scenes"]) & set(manifest["scenes"]):
        raise ValueError("Prior experiment scene leaked into fresh sample")
    forbidden = {"answer", "answers", "ref_captions", "obj_id", "references", "reference_answer"}

    def walk(value):
        if isinstance(value, dict):
            if forbidden & set(value):
                raise ValueError("Forbidden reference/target-object field in inference manifest")
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(manifest)
    for scene in manifest["scenes"].values():
        ids = [str(f["frame_id"]) for f in scene["frames"]]
        if len(ids) != 8 or len(set(ids)) != 8 or any(not re.fullmatch(r"[0-9]+", i) for i in ids):
            raise ValueError("Expected eight unique numeric frame labels")
        if check_images:
            for info in [*scene["frames"], scene["montage"]]:
                checked = shared.image_info(Path(info["path"]))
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
    if args.action == "select":
        s = freeze_selection(args.output)
        print(json.dumps({"status": "frozen", "questions": len(s["cases"]), "scenes": list(s["scenes"]),
                          "excluded_prior_scene_count": len(s["selection"]["excluded_prior_scenes"])}))
    elif args.action == "prepare":
        prepare(args.output, args.source_base, args.max_total_mib, args.workers)
    else:
        manifest = json.loads((args.output / "inference_manifest.json").read_text())
        validate_manifest(manifest)
        print(json.dumps({"status": "valid", **manifest["input_summary"]}))


if __name__ == "__main__":
    main()
