"""Render S5/Q5 from recognized single markers and predicted Mask3D objects."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import cv2
import numpy as np
from PIL import Image, ImageDraw

import baseline_v1
import factors_v1_prepare
import marker_removal
import run
from sparse_v1_predictions import select_ids


ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/sparse_v1'
FACTORS = ROOT / 'results/factors_v1'
BASE = ROOT / 'results/baseline_v1'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def image_from_bgr(bgr):
    image = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).convert('RGB')
    scale = min(1, 512 / max(image.size))
    return image.resize((int(image.width * scale), int(image.height * scale)), Image.Resampling.NEAREST)


def render_frame_bgr(original, cleaned, singles, keep_ids):
    """Paste only selected recognized circles using the requested radius r+4."""
    if original.shape != cleaned.shape:
        raise ValueError('Original and cleaned frame dimensions differ')
    output = cleaned.copy()
    restored = []
    for index, marker in enumerate(singles):
        if marker['status'] != 'recognized' or not marker.get('in_bounds') or marker['id'] not in keep_ids:
            continue
        mask = np.zeros(original.shape[:2], np.uint8)
        cv2.circle(mask, (round(marker['x']), round(marker['y'])), round(marker['r']) + 4, 255, -1)
        output[mask > 0] = original[mask > 0]
        restored.append(dict(marker_index=index, id=marker['id']))
    return output, restored


def save_render(image, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(destination)
    image.save(destination, quality=95)
    return sha(destination)


def answer_free_cases():
    plan_path = FACTORS / 'test_request_plan.json'
    sidecar = plan_path.with_suffix('.sha256.json')
    if sha(plan_path) != read(sidecar)['sha256']:
        raise ValueError('Frozen factors request-plan checksum differs')
    cells = [c for c in read(plan_path)['cells'] if c['config'] == 'M_N_4']
    if len(cells) != 500 or len({(c['scene_id'], str(c['qid'])) for c in cells}) != 500:
        raise ValueError('Expected exactly 500 distinct answer-free test questions')
    cases = []
    for cell in cells:
        question = cell['question']
        if baseline_v1.prompt({'prompt': question}, 'P') != cell['prompt']:
            raise ValueError('Frozen question/prompt mismatch')
        cases.append({name: cell[name] for name in ('scene_id', 'qid', 'question', 'prompt', 'images', 'image_sha256')})
    return sorted(cases, key=lambda c: (c['scene_id'], str(c['qid'])))


def contact_sheet(questions, path):
    randomizer = random.Random(0)
    sample = randomizer.sample(questions, 8)
    selected = []
    width, height, header = 512, 512, 38
    sheet = Image.new('RGB', (3 * width, (height + header) * len(sample)), 'white')
    draw = ImageDraw.Draw(sheet)
    for index, case in enumerate(sample):
        frame = randomizer.randrange(4)
        y = index * (height + header)
        selected.append(dict(scene_id=case['scene_id'], qid=case['qid'], frame_index=frame))
        for column, condition in enumerate(('M_N_4', 'S5_4', 'Q5_4')):
            filename = case[condition]['images'][frame]
            count = case[condition]['retained_counts'][frame]
            draw.text((column * width + 5, y + 5),
                      f"{case['scene_id']} / q{case['qid']} / frame{frame} / {condition} / {count}", fill='black')
            with Image.open(filename) as image:
                sheet.paste(image, (column * width + (width - image.width) // 2,
                                   y + header + (height - image.height) // 2))
    sheet.save(path, quality=95, subsampling=0)
    return selected


def render(qa_passed=False):
    if not qa_passed:
        raise ValueError('OCR quality gate must pass before rendering')
    output = OUT / 'render_manifest.json'
    if output.exists() or (OUT / 'rendered').exists():
        raise FileExistsError('Sparse rendering artifacts already exist')
    ocr_path, metadata_path = OUT / 'ocr_detections.json', OUT / 'mask3d_predictions.json'
    detections = read(ocr_path)
    metadata = read(metadata_path)
    frames_by_path = {row['path']: row for row in detections['frames']}
    if len(frames_by_path) != 188:
        raise ValueError('Expected 188 distinct four-view test frames')
    scenes = factors_v1_prepare.input_manifest()
    cases = answer_free_cases()
    grouped = defaultdict(list)
    for case in cases:
        grouped[case['scene_id']].append(case)
    if set(grouped) != set(scenes):
        raise ValueError('Test question and image scene sets differ')
    qa = read(FACTORS / 'marker_qa.json')
    unmarked_by_source = {row['original']: row for row in qa['frames']}
    questions, frame_report, s5_report, image_hashes = [], [], {}, {}
    single_areas, cluster_area = [], 0
    for scene_id, scene_cases in sorted(grouped.items()):
        entry = scenes[scene_id]
        marked_paths = run.select_frames(entry['P'][1:], 4)
        source_paths = [(BASE / 'assets' / entry['P_original_images'][entry['P'].index(path)]).resolve()
                        for path in marked_paths]
        frames = [frames_by_path[str(path)] for path in source_paths]
        for frame, path in zip(frames, source_paths, strict=True):
            if frame['scene_id'] != scene_id or frame['source_sha256'] != sha(path):
                raise ValueError(f'Frozen OCR source differs: {path}')
        ids = [[marker['id'] for marker in frame['singles']
                if marker['status'] == 'recognized' and marker.get('in_bounds')] for frame in frames]
        scene_metadata = metadata['scenes'][scene_id]
        s5 = select_ids(ids, scene_metadata)
        s5_case = dict(images=[], retained_counts=[], selected_ids=s5['ids'])
        cleaned_frames = []
        for frame_index, (frame, source, marked) in enumerate(zip(frames, source_paths, marked_paths, strict=True)):
            original = cv2.imread(str(source))
            if original is None:
                raise ValueError(f'Cannot read original frame: {source}')
            clean, removal = marker_removal.remove(original)
            if len(removal['markers']) != len(frame['singles']) + len(frame['clusters']):
                raise ValueError(f'Marker detector changed since OCR: {source}')
            cleaned_frames.append((original, clean, frame, source))
            output_bgr, restored = render_frame_bgr(original, clean, frame['singles'], s5['ids'])
            destination = OUT / 'rendered/S5' / scene_id / source.name
            image_hashes[str(destination)] = save_render(image_from_bgr(output_bgr), destination)
            s5_case['images'].append(str(destination))
            s5_case['retained_counts'].append(len(restored))
            single_areas.extend(marker['fill'] * np.pi * marker['r'] ** 2 for marker in frame['singles'])
            cluster_area += sum(cluster['area'] for cluster in frame['clusters'])
            frame_report.append(dict(scene_id=scene_id, frame_index=frame_index, original=str(source), marked=marked,
                                     singles=len(frame['singles']), clusters=len(frame['clusters']),
                                     recognized_single_markers=len(ids[frame_index]), s5_retained=len(restored)))
        s5_report[scene_id] = s5
        rendered_q5 = {}
        for case in scene_cases:
            if case['images'] != marked_paths or case['image_sha256'] != [sha(p) for p in marked_paths]:
                raise ValueError('Four-frame image order or content differs from frozen M_N_4')
            digest = hashlib.sha256(case['question'].encode()).hexdigest()
            q5 = select_ids(ids, scene_metadata, case['question'])
            if digest not in rendered_q5:
                q5_case = dict(images=[], retained_counts=[], selected_ids=q5['ids'], matched=bool(q5['ids']))
                for original, clean, frame, source in cleaned_frames:
                    output_bgr, restored = render_frame_bgr(original, clean, frame['singles'], q5['ids'])
                    destination = OUT / 'rendered/Q5' / scene_id / digest / source.name
                    image_hashes[str(destination)] = save_render(image_from_bgr(output_bgr), destination)
                    if not q5['ids'] and image_hashes[str(destination)] != unmarked_by_source[str(source)]['unmarked_sha256']:
                        raise ValueError('Empty Q5 image differs from frozen U_N_4')
                    q5_case['images'].append(str(destination))
                    q5_case['retained_counts'].append(len(restored))
                rendered_q5[digest] = q5_case
            dense = dict(images=marked_paths, retained_counts=[len(frame['singles']) for frame in frames],
                         cluster_counts=[len(frame['clusters']) for frame in frames])
            questions.append(dict(scene_id=scene_id, qid=case['qid'], question=case['question'], prompt=case['prompt'],
                                  question_sha256=digest, M_N_4=dense, S5_4=s5_case, Q5_4=rendered_q5[digest]))
        print(f'Rendered {scene_id}; {len(questions)}/500 questions', flush=True)
    means = {condition: float(np.mean([count for case in questions for count in case[condition]['retained_counts']]))
             for condition in ('M_N_4', 'S5_4', 'Q5_4')}
    no_match = sum(not case['Q5_4']['matched'] for case in questions)
    median_area = float(np.median(single_areas))
    estimated_cluster_circles = cluster_area / median_area
    sampled = contact_sheet(questions, OUT / 'render_contact_sheet.jpg')
    sources = [ocr_path, metadata_path, FACTORS / 'test_request_plan.json',
               ROOT / 'sparse_v1_predictions.py', ROOT / 'marker_removal.py',
               ROOT / 'spatial_scoring.py', Path(__file__).resolve()]
    result = dict(schema='sparse-v1-render-1', questions=questions, scene_s5=s5_report, frames=frame_report,
                  sources={str(path): sha(path) for path in sources}, images=image_hashes,
                  summary=dict(question_count=500, frames=188, mean_markers_per_question_frame=means,
                               q5_without_match=no_match, q5_without_match_fraction=no_match / 500,
                               cluster_count=sum(row['clusters'] for row in frame_report),
                               cluster_frames=sum(bool(row['clusters']) for row in frame_report),
                               cluster_red_area_pixels=cluster_area, median_single_red_area_pixels=median_area,
                               estimated_cluster_circles=estimated_cluster_circles), contact_sample=sampled)
    write_new(output, result)
    with (OUT / 'render_qa.md').open('x', encoding='utf-8') as stream:
        stream.write(f"""# 稀疏编号图像质控

测试集共 500 题、47 场景，每题沿用同一组 4 帧，共 188 张不同原帧。S5 图在同一场景内共享，Q5 图按场景及问题文字 SHA256 保存。所有图先在原始分辨率上去编号，再将保留编号的圆心半径 r+4 范围内原像素贴回，最后用 RGB、NEAREST、长边 512、JPEG 质量 95 保存。

按 500 题 × 4 帧加权，每帧平均单独圆点数为密集 M_N_4 {means['M_N_4']:.4f}、S5 {means['S5_4']:.4f}、Q5 {means['Q5_4']:.4f}。密集计数仅计检测到的单独圆点，重叠簇单列。Q5 有 {no_match}/500 题（{no_match / 500:.2%}）没有匹配，四帧全部不保留编号，图像字节均与已有 U_N_4 对应帧一致。

188 张不同帧中有 {result['summary']['cluster_frames']} 张包含重叠编号簇，共 {result['summary']['cluster_count']} 簇。簇的红色连通域总面积 {cluster_area} 像素，除以单独圆点红面积中位数 {median_area:.2f}，估计覆盖约 {estimated_cluster_circles:.2f} 个圆点。此为面积近似，不能作为实例数。排序只用了能识别的单个圆点；无法确定多少本应入选的物体因重叠簇而丢失。

种子 0 随机抽取 8 个题目-帧观察，按密集、S5、Q5 三列生成 [对照拼图](render_contact_sheet.jpg)。抽样及逐题保留编号、逐帧保留数、文件 SHA256 均见 [渲染清单](render_manifest.json)。
""")
    print(json.dumps(result['summary'], ensure_ascii=False), flush=True)
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qa-passed', action='store_true')
    render(parser.parse_args().qa_passed)
