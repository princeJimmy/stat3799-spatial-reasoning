#!/usr/bin/env python3
"""3D object list as text evidence (objlist_v1): list building and prompt formatting.

The list comes from the GPT4Scene authors' Mask3D predictions
(scannet_mask3d_val_attributes.pt): one predicted class per instance and, for
the first 100 instances, an axis-aligned box (center x, y, z; size dx, dy, dz)
in metres. Instance index k is the red number k drawn on the marked frames and
the BEV image (verified in results/objlist_v1/ID_ALIGNMENT.md).

`build` needs PyTorch once and writes results/objlist_v1/object_lists.json for
the dev and test scenes; everything else is pure Python so the runner does not
need PyTorch. No reference answers are read here.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/objlist_v1"
ATTRS = ROOT / "results/protocol_revision_v2/metadata_sources/GPT4Scene-Val-Annotation_scannet_mask3d_val_attributes.pt"
DEV_SET = ROOT / "results/improve_v1/dev_set.json"
TEST_SET = ROOT / "results/baseline_v1/resume_20261102_01/final/eval_set.json"
LISTS = OUT / "object_lists.json"
STRUCTURAL = frozenset({"ceiling", "floor", "wall"})
MAX_WITH_BOX = 100
DUPLICATE_CENTER_M = 0.25
VERSION = "objlist_v1_format_2"

HEADER_COORDS = (
    "Scene object list, predicted by a 3D detector. It may miss objects, list one object twice, "
    "or give a wrong label. Each ID equals the red number drawn on the images. Positions are in metres: "
    "x and y are horizontal room coordinates, z is the height of the object's centre above the floor; "
    "size is width x depth x height. Use the list together with the images to find, count and locate "
    "objects; when the list and the images disagree, trust the images. Answer with object names, never IDs."
)
HEADER_LABELS = (
    "Scene object list, predicted by a 3D detector. It may miss objects, list one object twice, "
    "or give a wrong label. Each ID equals the red number drawn on the images. Use the list together "
    "with the images to find, count and locate objects; when the list and the images disagree, trust "
    "the images. Answer with object names, never IDs."
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build():
    import torch  # only needed here
    attrs = torch.load(ATTRS, weights_only=True, map_location="cpu")
    scenes = sorted({r["scene_id"] for r in json.loads(DEV_SET.read_text())} |
                    {r["scene_id"] for r in json.loads(TEST_SET.read_text())})
    lists, stats = {}, {}
    for scene in scenes:
        objects, locs = attrs[scene]["objects"], attrs[scene]["locs"].tolist()
        rows = []
        for i in range(min(MAX_WITH_BOX, len(locs))):
            label = str(objects[i]).strip()
            if label.lower() in STRUCTURAL:
                continue
            c, s = locs[i][:3], locs[i][3:]
            rows.append({"id": i, "label": label, "center": [round(v, 2) for v in c],
                         "size": [round(v, 2) for v in s]})
        rows, dropped = dedupe(rows)
        lists[scene] = rows
        stats[scene] = {"predicted_instances": len(objects), "with_box": len(locs), "listed": len(rows),
                        "dropped_duplicates": dropped}
    OUT.mkdir(parents=True, exist_ok=True)
    LISTS.write_text(json.dumps({"version": VERSION, "source": str(ATTRS.relative_to(ROOT)),
                                 "source_sha256": sha(ATTRS), "dropped_labels": sorted(STRUCTURAL), "duplicate_rule": "same label, centre distance < 0.25 m, keep lower ID",
                                 "max_instances_with_box": MAX_WITH_BOX, "stats": stats, "lists": lists},
                                ensure_ascii=False, indent=1) + "\n")
    return lists


def dedupe(rows):
    """Drop a later entry with the same label whose centre lies within 0.25 m of a kept one."""
    kept, dropped = [], []
    for r in rows:
        twin = next((k for k in kept if k["label"].lower() == r["label"].lower() and
                     sum((a - b) ** 2 for a, b in zip(k["center"], r["center"])) ** 0.5 < DUPLICATE_CENTER_M), None)
        if twin is None:
            kept.append(r)
        else:
            dropped.append({"id": r["id"], "duplicate_of": twin["id"]})
    return kept, dropped


def load_lists():
    return json.loads(LISTS.read_text())["lists"]


def fmt(value):
    return f"{value:.1f}"


def format_list(rows, coords=True):
    lines = [HEADER_COORDS if coords else HEADER_LABELS]
    for r in rows:
        line = f"OBJ{r['id']:03d} {r['label']}"
        if coords:
            x, y, z = r["center"]
            dx, dy, dz = r["size"]
            line += f" (x={fmt(x)}, y={fmt(y)}, z={fmt(z)}; size {fmt(dx)}x{fmt(dy)}x{fmt(dz)})"
        lines.append(line)
    return "\n".join(lines)


def with_list(question_prompt, rows, coords=True):
    """Object list block placed before the existing question prompt."""
    return format_list(rows, coords) + "\n\n" + question_prompt


VARIANTS = {
    # name: (input key in the existing manifests, coords, few-shot style S2 + S1 post-processing)
    "L1": {"input": "P", "coords": True, "fewshot": False, "drop_bev": False},
    "L2": {"input": "P", "coords": False, "fewshot": False, "drop_bev": False},
    "L3": {"input": "frames16", "coords": True, "fewshot": False, "drop_bev": True},
    "L4": {"input": "P", "coords": True, "fewshot": True, "drop_bev": False},
}


def images_for(paths, drop_bev):
    if not drop_bev:
        return list(paths)
    kept = [p for p in paths if "3D_with_text" not in Path(p).name]
    if len(kept) != len(paths) - 1:
        raise ValueError("expected exactly one BEV image to drop")
    return kept


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("build", "show"))
    p.add_argument("--scene", default="scene0011_00")
    a = p.parse_args()
    if a.command == "build":
        lists = build()
        print(json.dumps({"scenes": len(lists), "mean_listed": round(sum(map(len, lists.values())) / len(lists), 1)}))
    else:
        print(format_list(load_lists()[a.scene]))


if __name__ == "__main__":
    main()
