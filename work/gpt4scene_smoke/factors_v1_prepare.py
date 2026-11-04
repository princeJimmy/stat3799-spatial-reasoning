"""Prepare registered full-resolution marker removal and an offline QA sheet."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import random

import cv2
from PIL import Image, ImageDraw

import factors_v1 as factors


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/factors_v1'
BASE = ROOT / 'results/baseline_v1'
INPUTS = BASE / 'input_manifest.json'
ARCHIVED_INPUTS = BASE / 'resume_20261102_01/final/input_manifest.json'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def input_manifest():
    frozen = read(BASE / 'frozen_hashes.json')
    if sha(INPUTS) != frozen['input_manifest.json']:
        raise ValueError('Frozen baseline input manifest changed')
    scenes = read(INPUTS)
    if scenes != read(ARCHIVED_INPUTS) or len(scenes) != 47:
        raise ValueError('Baseline test scene manifests differ')
    return scenes


def frame_jobs(scenes):
    for scene, entry in sorted(scenes.items()):
        marked = factors.images_for(entry['P'], 'M_N_32')
        originals = entry['P_original_images']
        if len(originals) != 33 or '3D_with_text' not in Path(originals[0]).name:
            raise ValueError(f'Unexpected full-resolution list for {scene}')
        for index, (old, original) in enumerate(zip(marked, originals[1:], strict=True)):
            rel = Path(original)
            if rel.parent.name != scene or not Path(old).name.endswith('_' + rel.name):
                raise ValueError(f'Original and marked frame mismatch: {scene} #{index}')
            src = (BASE / 'assets' / rel).resolve()
            if not src.is_relative_to((BASE / 'assets').resolve()) or not src.is_file():
                raise ValueError(f'Original frame missing: {src}')
            dst = OUT / 'unmarked' / scene / rel.name
            yield scene, index, str(old), src, dst


def process_frame(job):
    scene, index, marked, src, dst = job
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    original_rel = src.relative_to(BASE / 'assets').as_posix()
    receipt = read(BASE / 'asset_logs' / (hashlib.sha256(original_rel.encode()).hexdigest() + '.json'))
    original_sha = sha(src)
    if receipt['path'] != original_rel or receipt['sha256'] != original_sha:
        raise ValueError(f'Original frame differs from its baseline receipt: {src}')
    info = factors.make_unmarked_p_image(src, dst)
    with Image.open(marked) as before, Image.open(dst) as after:
        if before.size != after.size or after.mode != 'RGB':
            raise ValueError(f'Unmarked image shape or mode differs: {dst}')
    return dict(scene_id=scene, frame_index=index, original=str(src),
                original_sha256=original_sha, marked=marked, unmarked=str(dst),
                unmarked_sha256=sha(dst), **info)


def contact_sheet(rows, path):
    width, height, label, cols = 512, 512, 34, 4
    sheet = Image.new('RGB', (2 * width * cols, (height + label) * ((len(rows) + cols - 1) // cols)), 'white')
    draw = ImageDraw.Draw(sheet)
    for i, row in enumerate(rows):
        x, y = (i % cols) * 2 * width, (i // cols) * (height + label)
        name = f"{i + 1:02d}  {row['scene_id']}/{Path(row['original']).name}"
        for offset, key, title in ((0, 'marked', 'Before'), (width, 'unmarked', 'After')):
            draw.text((x + offset + 6, y + 7), f'{name}  |  {title}', fill='black')
            with Image.open(row[key]) as frame:
                sheet.paste(frame, (x + offset + (width - frame.width) // 2,
                                    y + label + (height - frame.height) // 2))
    sheet.save(path, quality=93, subsampling=0)


def summarize(rows):
    residual = sum(row['residual_markers'] > 0 for row in rows)
    return dict(frames=len(rows), scenes=len({row['scene_id'] for row in rows}),
                markers_removed=sum(row['markers_removed'] for row in rows),
                marker_clusters_removed=sum(row['marker_clusters_removed'] for row in rows),
                residual_markers=sum(row['residual_markers'] for row in rows),
                frames_with_residual=residual, residual_frame_rate=residual / len(rows),
                frames_without_detected_markers=sum(
                    row['markers_removed'] == row['marker_clusters_removed'] == 0 for row in rows),
                residual_frame_threshold=0.05, passed=residual * 20 <= len(rows))


def main():
    outputs = ('marker_qa.json', 'marker_qa.md', 'qa_contact_sheet.jpg', 'unmarked')
    if any((OUT / name).exists() for name in outputs):
        raise FileExistsError('QA outputs already exist')
    jobs = list(frame_jobs(input_manifest()))
    if len(jobs) != 1504 or len({job[-1] for job in jobs}) != len(jobs):
        raise ValueError('Expected 1504 distinct test frames')
    cv2.setNumThreads(1)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for row in pool.map(process_frame, jobs):
            rows.append(row)
            if len(rows) % 128 == 0:
                print(f'Processed {len(rows)}/{len(jobs)} frames', flush=True)
    counts = summarize(rows)
    selected = random.Random(0).sample(rows, 40)
    contact_sheet(selected, OUT / 'qa_contact_sheet.jpg')
    report = dict(summary=counts, seed=0, sample=[row['original'] for row in selected],
                  opencv_version=cv2.__version__, input_manifest_sha256=sha(INPUTS),
                  contact_sheet_sha256=sha(OUT / 'qa_contact_sheet.jpg'), frames=rows)
    with (OUT / 'marker_qa.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write('\n')
    with (OUT / 'marker_qa.md').open('x', encoding='utf-8') as stream:
        stream.write(f"""# factors_v1 去编号质控

处理了 baseline_v1 冻结测试集的 {counts['scenes']} 个场景、{counts['frames']} 张原始分辨率帧。按预注册先修复原图，再以 P 的方式缩放并保存。去除单独编号 {counts['markers_removed']} 个、重叠编号簇 {counts['marker_clusters_removed']} 个。处理前未检出单独编号或编号簇的帧有 {counts['frames_without_detected_markers']} 张。

处理后自动检测到 {counts['residual_markers']} 个残留编号，分布在 {counts['frames_with_residual']}/{counts['frames']} 张帧上（{counts['residual_frame_rate']:.2%}）。预注册阈值为 5%，自动质控{'通过' if counts['passed'] else '未通过'}。

从按场景和 P 帧顺序排列的全集中用种子 0 抽取 40 张帧。每对左侧是冻结的带编号 P 帧，右侧是修复后的帧，均以模型输入尺寸显示。见 [对照拼图](qa_contact_sheet.jpg) 和 [逐帧记录](marker_qa.json)。自动检测使用原有编号检测器，人工目视复核待确认。
""")
    print(json.dumps(counts, ensure_ascii=False), flush=True)
    return 0 if counts['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
