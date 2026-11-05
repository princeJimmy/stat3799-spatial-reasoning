"""Offline template OCR for the white digits in GPT4Scene red markers."""
import argparse
import hashlib
import json
from pathlib import Path
import random

import cv2
import numpy as np
from PIL import Image, ImageDraw

import marker_removal
import run

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/sparse_v1'
DEV = ROOT / 'results/improve_v1'
GLYPH_SIZE = (20, 28)
DEFAULT_THRESHOLD = .78


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def normalize_glyph(mask):
    ys, xs = np.where(mask > 0)
    if not len(xs):
        raise ValueError('Empty digit mask')
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    width, height = GLYPH_SIZE
    scale = min((width - 4) / crop.shape[1], (height - 4) / crop.shape[0])
    fitted = cv2.resize(crop, (max(1, round(crop.shape[1] * scale)),
                               max(1, round(crop.shape[0] * scale))), interpolation=cv2.INTER_NEAREST)
    output = np.zeros((height, width), np.uint8)
    x, y = (width - fitted.shape[1]) // 2, (height - fitted.shape[0]) // 2
    output[y:y + fitted.shape[0], x:x + fitted.shape[1]] = fitted
    return output


def digit_components(bgr, marker):
    """Threshold only the circular interior, then read connected glyphs left to right."""
    cx, cy, radius = marker['x'], marker['y'], marker['r']
    x0, y0 = max(0, int(cx - radius)), max(0, int(cy - radius))
    x1, y1 = min(bgr.shape[1], int(cx + radius) + 1), min(bgr.shape[0], int(cy + radius) + 1)
    crop = bgr[y0:y1, x0:x1]
    yy, xx = np.ogrid[y0:y1, x0:x1]
    interior = (xx - cx) ** 2 + (yy - cy) ** 2 < (radius * .82) ** 2
    white = ((crop > 200).all(axis=2) & interior).astype(np.uint8) * 255
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    components = []
    for index in range(1, count):
        x, y, width, height, area = stats[index]
        if area < 2 or height < max(3, round(radius * .22)):
            continue
        components.append(dict(x=int(x), y=int(y), width=int(width), height=int(height),
                               area=int(area), mask=(labels[y:y + height, x:x + width] == index).astype(np.uint8) * 255))
    separated = [piece for component in components for piece in split_touching(component)]
    return sorted(separated, key=lambda c: c['x'])


def split_touching(component):
    """Cut a thin interior white bridge between horizontally touching digits.

    Development markers 40 contain one48x34 component with a one-pixel bridge.
    A split is accepted only when both sides retain nearly full glyph height.
    """
    mask = component['mask']
    height, width = mask.shape
    if width <= height * 1.02:
        return [component]
    projection = (mask > 0).sum(axis=0)
    lo, hi = max(1, round(height * .24)), min(width - 1, width - round(height * .24))
    if lo >= hi:
        return [component]
    cut = lo + int(np.argmin(projection[lo:hi]))
    if projection[cut] > max(2, height * .10):
        return [component]
    parts = []
    for offset, piece in ((0, mask[:, :cut]), (cut, mask[:, cut:])):
        yy, xx = np.where(piece > 0)
        if not len(xx):
            return [component]
        x, y = int(xx.min()), int(yy.min())
        w, h = int(xx.max() - x + 1), int(yy.max() - y + 1)
        if h < .65 * height or w < .22 * height:
            return [component]
        parts.append(dict(x=component['x'] + offset + x, y=component['y'] + y,
                          width=w, height=h, area=int(len(xx)), mask=piece[y:y + h, x:x + w]))
    return [result for piece in parts for result in split_touching(piece)]


def aligned_digits(components):
    heights = [component['height'] for component in components]
    reference = float(np.median(heights))
    centers = [component['y'] + component['height'] / 2 for component in components]
    tops = [component['y'] for component in components]
    bottoms = [component['y'] + component['height'] for component in components]
    return (min(heights) >= .6 * max(heights)
            and max(centers) - min(centers) <= .25 * reference
            and min(bottoms) - max(tops) >= .65 * min(heights))


def marker_crop(bgr, marker):
    x, y, radius = marker['x'], marker['y'], marker['r'] + 4
    return bgr[max(0, int(y - radius)):min(bgr.shape[0], int(y + radius) + 1),
               max(0, int(x - radius)):min(bgr.shape[1], int(x + radius) + 1)]


def development_frames():
    manifest = read(DEV / 'input_manifest.json')
    cases = read(DEV / 'dev_request_plan.json')['cells']
    scenes = sorted({row['scene_id'] for row in cases if row['config'] == 'P0'})
    for scene in scenes:
        entry = manifest[scene]
        marked = run.select_frames(entry['P'][1:], 4)
        for path in marked:
            index = entry['P'].index(path)
            source = DEV / 'assets' / entry['P_original_images'][index]
            yield scene, source


def build_candidates(max_digits=240):
    folder = OUT / 'template_candidates'
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for scene, source in development_frames():
        bgr = cv2.imread(str(source))
        if bgr is None:
            raise ValueError(source)
        singles, _, _ = marker_removal.find_markers(bgr, with_clusters=True)
        for marker_index, marker in enumerate(singles):
            components = digit_components(bgr, marker)
            if not 1 <= len(components) <= 3:
                continue
            for digit_index, component in enumerate(components):
                identity = len(rows)
                glyph = normalize_glyph(component['mask'])
                glyph_path = folder / f'{identity:04d}.png'
                circle_path = folder / f'{identity:04d}_circle.png'
                cv2.imwrite(str(glyph_path), glyph)
                cv2.imwrite(str(circle_path), marker_crop(bgr, marker))
                rows.append(dict(candidate_id=identity, scene_id=scene, source=str(source), source_sha256=sha(source),
                                 marker_index=marker_index, digit_index=digit_index, marker=marker,
                                 glyph=str(glyph_path), circle=str(circle_path)))
                if len(rows) >= max_digits:
                    break
            if len(rows) >= max_digits:
                break
        if len(rows) >= max_digits:
            break
    # Every candidate is unlabeled. Labels are supplied only after visual review.
    write_new(OUT / 'template_candidates.json', rows)
    candidate_sheet(rows, OUT / 'template_candidates.jpg')
    print(json.dumps(dict(candidates=len(rows), sheet=str(OUT / 'template_candidates.jpg'))))


def candidate_sheet(rows, path):
    columns, tw, th = 8, 190, 140
    sheet = Image.new('RGB', (columns * tw, ((len(rows) + columns - 1) // columns) * th), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(rows):
        x, y = (i % columns) * tw, (i // columns) * th
        with Image.open(row['circle']) as im:
            im.thumbnail((115, 110))
            fitted = im.resize((im.width * 2, im.height * 2), Image.Resampling.NEAREST)
            fitted.thumbnail((115, 110))
            sheet.paste(fitted, (x, y + 20))
        with Image.open(row['glyph']) as im:
            sheet.paste(im.resize((60, 84), Image.Resampling.NEAREST).convert('RGB'), (x + 120, y + 25))
        draw.text((x + 4, y + 3), f"ID {row['candidate_id']:03d}; digit #{row['digit_index']}", fill='black')
    sheet.save(path, quality=95)


def load_templates(label_file=None):
    label_file = label_file or OUT / 'template_labels.json'
    labels = read(label_file)
    rows = {row['candidate_id']: row for row in read(OUT / 'template_candidates.json')}
    templates = {}
    for digit in map(str, range(10)):
        ids = labels[digit]
        if len(ids) < 3 or len(set(ids)) != len(ids):
            raise ValueError('Each digit requires at least three distinct visually labeled samples')
        templates[digit] = [cv2.imread(rows[index]['glyph'], cv2.IMREAD_GRAYSCALE) for index in ids]
        if any(t is None or t.shape != (GLYPH_SIZE[1], GLYPH_SIZE[0]) for t in templates[digit]):
            raise ValueError('Template file missing or wrong shape')
    return templates


def recognize_marker(bgr, marker, templates, threshold=DEFAULT_THRESHOLD):
    components = digit_components(bgr, marker)
    if not 1 <= len(components) <= 3:
        return dict(id=None, reason='digit_count', digit_count=len(components), scores=[])
    if not aligned_digits(components):
        return dict(id=None, reason='non_horizontal_digit_layout', digit_count=len(components), scores=[])
    digits, scores = [], []
    for component in components:
        glyph = normalize_glyph(component['mask'])
        matches = {digit: max(float(cv2.matchTemplate(glyph, template, cv2.TM_CCOEFF_NORMED)[0, 0])
                              for template in versions) for digit, versions in templates.items()}
        best = max(matches, key=matches.get)
        digits.append(best)
        scores.append(matches[best])
    text = ''.join(digits)
    if min(scores) < threshold:
        return dict(id=None, reason='low_correlation', digit_count=len(components), scores=scores, tentative=text)
    return dict(id=int(text), reason='recognized', digit_count=len(components), scores=scores, text=text)


def detect_frame(path, templates, threshold=DEFAULT_THRESHOLD, instance_count=None):
    """Return serializable detections; clusters are deliberately never OCR candidates."""
    bgr = cv2.imread(str(path))
    if bgr is None:
        raise ValueError(f'Cannot read {path}')
    singles, clusters, _ = marker_removal.find_markers(bgr, with_clusters=True)
    records = []
    for marker in singles:
        result = recognize_marker(bgr, marker, templates, threshold)
        identity = result['id']
        in_bounds = identity is not None and (instance_count is None or identity < instance_count)
        status = ('recognized' if in_bounds else 'out_of_bounds') if identity is not None else 'unknown'
        records.append(dict(marker, **result, score=min(result['scores']) if result['scores'] else None,
                            status=status, in_bounds=in_bounds,
                            digits=result.get('text', result.get('tentative'))))
    return dict(path=str(path), source_sha256=sha(path), width=int(bgr.shape[1]), height=int(bgr.shape[0]),
                threshold=threshold, instance_count=instance_count, singles=records,
                clusters=[dict(cluster, status='unknown', reason='overlapping_cluster', id=None) for cluster in clusters])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('candidates',))
    args = parser.parse_args()
    if args.action == 'candidates':
        build_candidates()


if __name__ == '__main__':
    main()
