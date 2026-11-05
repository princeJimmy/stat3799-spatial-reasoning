"""Offline preparation and inspection artifacts for sparse_v1."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random

import cv2
from PIL import Image, ImageDraw

import run
import sparse_v1_ocr as ocr

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/sparse_v1'


def read(path):
    return json.loads(path.read_text())


def test_frames():
    base = ROOT / 'results/baseline_v1'
    manifest = read(base / 'input_manifest.json')
    jobs = []
    for scene, entry in sorted(manifest.items()):
        for relative in run.select_frames(entry['P_original_images'][1:], 4):
            source = (base / 'assets' / relative).resolve()
            jobs.append((scene, source))
    if len(jobs) != 188:
        raise ValueError('Expected 188 frozen four-frame test images')
    return jobs


def detect():
    cv2.setNumThreads(1)
    templates = ocr.load_templates()
    predictions = read(OUT / 'mask3d_predictions.json')['scenes']
    def job(item):
        scene, source = item
        return dict(scene_id=scene, **ocr.detect_frame(source, templates, instance_count=predictions[scene]['predicted_instances']))
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = list(pool.map(job, test_frames()))
    singles = [dict(scene_id=f['scene_id'], path=f['path'], marker_index=i, **marker)
               for f in frames for i, marker in enumerate(f['singles'])]
    clusters = sum(len(f['clusters']) for f in frames)
    unknown = sum(marker['id'] is None for marker in singles)
    bounds = sum(marker['status'] == 'out_of_bounds' for marker in singles)
    stats = dict(frames=len(frames), circles=len(singles), clusters=clusters,
                 recognized=len(singles)-unknown-bounds, unknown=unknown, out_of_bounds=bounds,
                 unknown_single_rate=unknown/len(singles),
                 unknown_including_clusters_rate=(unknown+clusters)/(len(singles)+clusters))
    samples = random.Random(0).sample(singles, 120)
    width, height, columns = 160, 140, 10
    sheet = Image.new('RGB', (width*columns, height*12), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, sample in enumerate(samples):
        img = cv2.imread(sample['path'])
        crop = ocr.marker_crop(img, sample)
        patch = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)).resize((100,100), Image.Resampling.NEAREST)
        x,y = i%columns*width, i//columns*height
        sheet.paste(patch,(x+30,y+4))
        draw.text((x+5,y+108), f"#{i+1:03d} OCR={sample['id'] if sample['id'] is not None else '?'}",fill='black')
        draw.text((x+5,y+123), Path(sample['path']).name,fill='black')
    image_path=OUT/'ocr_contact_sheet.jpg'
    if image_path.exists():
        raise FileExistsError('Preserve previous OCR results before a new run')
    sheet.save(image_path,quality=98,subsampling=0)
    ocr.write_new(OUT/'ocr_detections.json',dict(summary=stats,frames=frames,sample=samples))
    print(json.dumps(stats))


if __name__ == '__main__':
    detect()
