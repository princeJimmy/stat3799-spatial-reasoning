#!/usr/bin/env python3
"""frames_v1: how few frames does Qwen3-VL-Plus need? Condition definitions only.

Motivated by Coarse Correspondences (arXiv 2408.00754), where GPT-4o with 4
marked frames beat GPT-4V with 8. All conditions reuse the frozen baseline_v1
P input of each test scene (image 0 = BEV, images 1..32 = marked frames at
512 px) and the unchanged P prompt; only which images are sent changes.
Frames are subsampled with run.select_frames (uniform, first and last kept),
the same rule improve_v1 and analysis_v2 used for frames8 / frames16.
"""
from pathlib import Path

import run

CONDITIONS = {
    # name: (keep BEV, number of marked frames)
    "F8": (True, 8),
    "F4": (True, 4),
    "F4_noBEV": (False, 4),
}
NONINFERIORITY_MARGIN_PP = 3.0
FAMILY_ALPHA = 0.05


def images_for(p_images, condition):
    """p_images: the frozen P list, BEV first. Returns the images to send, in order."""
    keep_bev, n = CONDITIONS[condition]
    paths = list(p_images)
    if len(paths) != 33 or "3D_with_text" not in Path(paths[0]).name:
        raise ValueError("expected the frozen P input: BEV followed by 32 frames")
    if any("3D_with_text" in Path(p).name for p in paths[1:]):
        raise ValueError("BEV must appear only first")
    frames = run.select_frames(paths[1:], n)
    return ([paths[0]] if keep_bev else []) + frames


def ci_level():
    """Bonferroni-adjusted two-sided level for the three non-inferiority decisions."""
    return 1 - FAMILY_ALPHA / len(CONDITIONS)
