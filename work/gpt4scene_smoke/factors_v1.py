#!/usr/bin/env python3
"""factors_v1: separate effects of ID markers, BEV and frame count for Qwen3-VL-Plus.

Requested by the PhD mentor after reading Coarse Correspondences (arXiv 2408.00754).
Every condition starts from the frozen baseline_v1 P input of each test scene
(image 0 = marked BEV, images 1..32 = marked frames resized to 512 px) and the
unchanged P prompt. Conditions only change which images are sent and whether
the frames' ID markers were removed.

The authors release only marked frames, so "unmarked" frames are made by
inpainting the markers out of the full-resolution originals (marker_removal.py)
and then resizing exactly as baseline_v1 did for P (RGB, NEAREST, long edge 512,
JPEG quality 95). They approximate, not reproduce, raw frames.
"""
import json
from pathlib import Path

import cv2
from PIL import Image

import marker_removal
import run

# name: (markers on frames, BEV, number of frames)
CONDITIONS = {
    "M_B_32": (True, True, 32),    # = baseline_v1 P, existing, not rerun
    "M_N_32": (True, False, 32),   # = analysis_v2 no_bev, existing, not rerun
    "M_B_8": (True, True, 8),
    "M_B_4": (True, True, 4),
    "M_N_8": (True, False, 8),
    "M_N_4": (True, False, 4),
    "U_N_32": (False, False, 32),
    "U_N_8": (False, False, 8),
    "U_N_4": (False, False, 4),
}
EXISTING = {"M_B_32": "baseline_v1 P", "M_N_32": "analysis_v2 no_bev (test)"}
NEW = [c for c in CONDITIONS if c not in EXISTING]


def _check_p(paths):
    if len(paths) != 33 or "3D_with_text" not in Path(paths[0]).name:
        raise ValueError("expected the frozen P input: BEV followed by 32 frames")
    if any("3D_with_text" in Path(p).name for p in paths[1:]):
        raise ValueError("BEV must appear only first")


def images_for(p_images, condition, unmarked=None):
    """p_images: frozen P list (BEV first). unmarked: dict marked frame path -> unmarked path."""
    markers, bev, n = CONDITIONS[condition]
    paths = list(p_images)
    _check_p(paths)
    frames = run.select_frames(paths[1:], n)
    if not markers:
        if unmarked is None:
            raise ValueError("unmarked condition needs the marked->unmarked map")
        frames = [unmarked[p] for p in frames]
    return ([paths[0]] if bev else []) + frames


def make_unmarked_p_image(full_res_src, dst):
    """Inpaint markers at full resolution, then resize exactly like baseline_v1 P."""
    bgr = cv2.imread(str(full_res_src))
    if bgr is None:
        raise ValueError(f"cannot read {full_res_src}")
    clean, info = marker_removal.remove(bgr)
    im = Image.fromarray(cv2.cvtColor(clean, cv2.COLOR_BGR2RGB)).convert("RGB")
    scale = min(1, 512 / max(im.size))
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.NEAREST)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, quality=95)
    return {k: v for k, v in info.items() if k != "markers"}


def summary():
    return {"conditions": {k: dict(zip(("markers", "bev", "frames"), v)) for k, v in CONDITIONS.items()},
            "existing": EXISTING, "new": NEW, "marker_removal": marker_removal.VERSION}


if __name__ == "__main__":
    print(json.dumps(summary(), indent=1))
