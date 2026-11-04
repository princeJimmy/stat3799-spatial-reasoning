#!/usr/bin/env python3
"""Remove GPT4Scene object-ID markers from marked frames by inpainting.

The authors release only marked frames. Each 2D marker is a filled dark-red
disc (about RGB 140,0,0) with a white number. This module finds those discs
by colour, covers each disc (and its digits) with a slightly enlarged circle,
and fills the area with OpenCV inpainting. The result APPROXIMATES an
unmarked frame: small inpainting smudges remain where markers were.

Usage: python3 marker_removal.py <in.jpg> <out.jpg> [--report]
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

VERSION = "marker_removal_v3"
MIN_AREA = 250          # px of dark-red fill for one marker disc
MAX_DIAMETER = 120      # px; larger red regions are scene content, left alone
MIN_FILL = 0.45         # red pixels / enclosing-circle area (discs with digits ~0.6-0.8)
MARGIN = 4              # px added to the enclosing circle before inpainting
INPAINT_RADIUS = 5


def red_mask(bgr):
    b, g, r = cv2.split(bgr.astype(np.int16))
    return ((r >= 95) & (r <= 200) & (g <= 45) & (b <= 45) & (r - np.maximum(g, b) >= 80)).astype(np.uint8)


REFERENCE_WIDTH = 1296  # thresholds above are for the authors' full-resolution frames


CLUSTER_MAX = 3.0       # overlapping markers: component up to 3 disc diameters across
CLUSTER_PURITY = 0.7    # share of component pixels in the exact marker red


def marker_core(bgr):
    """The exact marker fill colour (about RGB 140,0,0), stricter than red_mask."""
    b, g, r = cv2.split(bgr.astype(np.int16))
    return (r >= 115) & (r <= 170) & (g <= 25) & (b <= 25)


def find_markers(bgr, with_clusters=False):
    s = bgr.shape[1] / REFERENCE_WIDTH
    min_area, max_diameter = MIN_AREA * s * s, MAX_DIAMETER * s
    mask = red_mask(bgr)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    core = marker_core(bgr)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    found, clusters = [], []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area:
            continue
        single = max(w, h) <= max_diameter and 0.6 <= w / max(h, 1) <= 1.6
        if single:
            pts = np.column_stack(np.where(labels == i))[:, ::-1].astype(np.float32)
            (cx, cy), radius = cv2.minEnclosingCircle(pts)
            fill = area / (np.pi * radius * radius)
            if fill >= MIN_FILL:
                found.append({"x": float(cx), "y": float(cy), "r": float(radius), "fill": round(float(fill), 3)})
                continue
        if max(w, h) <= CLUSTER_MAX * max_diameter:
            comp = labels == i
            if core[comp].mean() >= CLUSTER_PURITY:
                clusters.append({"label": i, "bbox": [int(x), int(y), int(w), int(h)], "area": int(area)})
    if with_clusters:
        return found, clusters, labels
    return found + clusters


def remove(bgr):
    s = bgr.shape[1] / REFERENCE_WIDTH
    singles, clusters, labels = find_markers(bgr, with_clusters=True)
    markers = singles + clusters
    cover = np.zeros(bgr.shape[:2], np.uint8)
    margin = max(1, round(MARGIN * max(s, 0.5)))
    for m in singles:
        cv2.circle(cover, (round(m["x"]), round(m["y"])), max(1, round(m["r"])) + margin, 255, -1)
    for c in clusters:
        comp = (labels == c["label"]).astype(np.uint8) * 255
        k = max(3, round(25 * s)) | 1   # close over the white digits inside the discs
        comp = cv2.morphologyEx(comp, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        comp = cv2.dilate(comp, np.ones((2 * margin + 1, 2 * margin + 1), np.uint8))
        cover = cv2.bitwise_or(cover, comp)
    out = cv2.inpaint(bgr, cover, max(2, round(INPAINT_RADIUS * max(s, 0.5))), cv2.INPAINT_TELEA) if markers else bgr.copy()
    return out, {"version": VERSION, "markers_removed": len(singles), "marker_clusters_removed": len(clusters), "covered_pixels": int((cover > 0).sum()),
                 "residual_markers": len(find_markers(out)), "markers": markers}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    img = cv2.imread(str(a.src))
    if img is None:
        raise SystemExit("cannot read " + str(a.src))
    out, info = remove(img)
    a.dst.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(a.dst), out, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if a.report:
        print(json.dumps({k: v for k, v in info.items() if k != "markers"}))


if __name__ == "__main__":
    main()
