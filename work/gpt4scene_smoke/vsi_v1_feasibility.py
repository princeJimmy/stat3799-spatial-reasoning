"""Answer-free, revision-pinned VSI-Bench/GPT4Scene coverage audit (no model calls)."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq
from fetch_sample import ARCHIVES, Budget, RangeArchive, validate

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/vsi_v1'
LOCAL = OUT / 'local_data'
VSI_REPO = 'nyu-visionx/VSI-Bench'
VSI_REV = '3a6a1cf9ac54c403509b15260897cc6ddc41b408'
IMAGE_REV = 'fd67d4e70c4ef8b623924c97251df09810406d90'
ANNOTATION_REV = '6e141f4a6fa8c1f42dd83fcd7d686786cc7ddfa3'
SCORER_REV = '51e089c3ae69b9435e9489058610f5b3964c56a8'
PARQUET = LOCAL / 'nyu-visionx__VSI-Bench/test_debiased.parquet'
SELECTION = LOCAL / 'alexzyqi__GPT4Scene-Val-Annotation/selected_images_mark_3D_val_32.json'
MASK = ROOT / 'results/protocol_revision_v2/metadata_sources/GPT4Scene-Val-Annotation_scannet_mask3d_val_attributes.pt'
TASKS = ('object_counting', 'object_abs_distance', 'object_size_estimation', 'room_size_estimation',
         'object_rel_distance', 'object_rel_direction', 'route_planning', 'obj_appearance_order')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if path.exists():
        if path.read_text(encoding='utf-8') != text:
            raise ValueError(f'Refusing to replace existing artifact: {path.name}')
    else:
        with path.open('x', encoding='utf-8') as stream:
            stream.write(text)


def task_group(name):
    return 'object_rel_direction' if name.startswith('object_rel_direction_') else name


def rows(include_questions=False):
    # Column projection is deliberate: neither feasibility nor inference reads ground_truth.
    columns = ['id', 'dataset', 'scene_name', 'question_type']
    if include_questions:
        columns += ['question', 'options']
    data = pq.read_table(PARQUET, columns=columns).to_pylist()
    selected = [r for r in data if r['dataset'] == 'scannet']
    if len(selected) < 400:
        raise ValueError('debiased_has_fewer_than_400: download the official full configuration before proceeding')
    if len({r['id'] for r in selected}) != len(selected):
        raise ValueError('Duplicate VSI question IDs')
    if any(task_group(r['question_type']) not in TASKS for r in selected):
        raise ValueError('Unrecognized VSI task')
    return selected


def verify_catalog():
    for repo, revision in ((VSI_REPO, VSI_REV), ('alexzyqi/GPT4Scene-All', IMAGE_REV),
                           ('alexzyqi/GPT4Scene-Val-Annotation', ANNOTATION_REV)):
        info = read(LOCAL / 'catalog' / (repo.replace('/', '__') + '.json'))
        if info['sha'] != revision:
            raise ValueError('Dataset repository revision changed')
    tree = {r['path']: r for r in read(LOCAL / 'catalog/alexzyqi__GPT4Scene-All_tree.json')}
    for meta in ARCHIVES.values():
        published = tree[meta['file']]
        if published['size'] != meta['size'] or published['lfs']['oid'] != meta['lfs_sha256']:
            raise ValueError('Range archive constants differ from pinned Hugging Face metadata')
    for path, expected in ((PARQUET, 'dd4fcb087f724652f9f178af4ff6ebf2be1eb11bf7ffba51ce2b8396329ee9e1'),
                           (MASK, '158c45db828ad3d047eedb07a7f25957a1bfd02c0d97e2e19391f0796ce92a71'),
                           (SELECTION, '3f7f7ab26b943cc10debd96c313a6fb7cfa29351dca3e021c311bf1de795d3b3')):
        if sha(path) != expected:
            raise ValueError(f'Downloaded metadata checksum differs: {path.name}')


def inventory(data):
    selected = read(SELECTION)
    masks = set(read(LOCAL / 'mask3d_scene_index.json'))
    entries = {e['name']: e for label in ('images_2D', 'images_3D')
               for e in read(LOCAL / 'zip_index' / f'{label}.json')}
    counts = Counter(r['scene_name'] for r in data)
    records = []
    for scene in sorted(counts):
        prefix = f'images_2D/val/2D_image_mark_val_64imgs/{scene}/'
        available = sorted(name for name in entries if name.startswith(prefix) and not name.endswith('/'))
        bev = f'images_3D/val/3D_BEV_mark_val/{scene}/{scene}_3D_with_text.jpg'
        paths = selected.get(scene)
        missing = []
        if not available:
            missing.append('marked_frame_directory_missing')
        if paths is None:
            missing.append('official_32_frame_selection_missing')
        else:
            if len(paths) != 33 or paths[0] != 'data/' + bev:
                raise ValueError(f'Unexpected official P input for {scene}')
            numbers = [int(Path(p).stem) for p in paths[1:]]
            if numbers != sorted(numbers) or len(set(numbers)) != 32:
                raise ValueError(f'Official frame order is not chronological: {scene}')
            if any(p.removeprefix('data/') not in entries for p in paths[1:]):
                missing.append('selected_marked_frames_missing')
        if bev not in entries:
            missing.append('bev_missing')
        if scene not in masks:
            missing.append('mask3d_scene_missing')
        records.append(dict(scene_id=scene, questions=counts[scene], covered=not missing,
                            available_marked_frames=len(available), missing_reasons=missing,
                            required_images=paths or []))
    return records, entries


def coverage_gate(data, covered_scenes):
    usable = [r for r in data if r['scene_name'] in covered_scenes]
    grouped = Counter(task_group(r['question_type']) for r in usable)
    enough_types = sum(grouped[t] >= 30 for t in TASKS)
    return dict(questions=len(usable), scenes=len(covered_scenes), task_counts=dict(grouped),
                raw_task_counts=dict(Counter(r['question_type'] for r in usable)),
                tasks_with_at_least_30=enough_types, passed=len(usable) >= 400 and enough_types >= 6)


def acquire(rel, entry):
    destination = LOCAL / 'assets' / rel
    candidates = [destination, ROOT / rel]
    candidates += [root / rel for root in sorted((ROOT / 'results').glob('*/assets'))]
    for path in candidates:
        if path.is_file():
            info = validate(path.read_bytes(), entry)
            return dict(path=rel, local_path=str(path.resolve()), source='reused_validated_local', **info)
    digest = hashlib.sha256(rel.encode()).hexdigest()
    logdir = LOCAL / 'asset_attempts'
    previous = list(logdir.glob(digest + '_*.json')) if logdir.exists() else []
    for index, host in enumerate(('huggingface.co', 'hf-mirror.com', 'huggingface.co', 'hf-mirror.com'), 1):
        number = len(previous) + index
        label = 'images_3D' if '/images_3D/' in rel else 'images_2D'
        budget = Budget(2 * 1024**2, 4 * 1024**2)
        arc = RangeArchive(label, budget, f'https://{host}/datasets/alexzyqi/GPT4Scene-All')
        arc.url = f'https://{host}/datasets/alexzyqi/GPT4Scene-All/resolve/{IMAGE_REV}/{arc.meta["file"]}'
        record = dict(path=rel, attempt=number, host=host, revision=IMAGE_REV)
        try:
            raw = arc.extract(entry)
            info = validate(raw, entry)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open('xb') as stream:
                stream.write(raw)
            record.update(status='ok', requests=budget.requests, info=info)
            save(logdir / f'{digest}_{number:02d}.json', record)
            return dict(path=rel, local_path=str(destination.resolve()), source='downloaded_range', **info)
        except Exception as exc:
            record.update(status='failed', error_type=type(exc).__name__, requests=budget.requests)
            save(logdir / f'{digest}_{number:02d}.json', record)
            if index < 4:
                time.sleep(2 ** (index - 1))
    return dict(path=rel, status='download_failed', attempts_recorded=len(previous) + 4)


def prepare(workers=8):
    verify_catalog()
    data = rows()
    scenes, entries = inventory(data)
    required = sorted({p for scene in scenes if scene['covered'] for p in scene['required_images']})
    files = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, result in enumerate(pool.map(lambda p: acquire(p, entries[p.removeprefix('data/')]), required), 1):
            files.append(result)
            if i % 50 == 0 or i == len(required):
                print('assets', i, '/', len(required), dict(Counter(f.get('source', f.get('status')) for f in files)), flush=True)
    failed = {f['path'] for f in files if f.get('status') == 'download_failed'}
    for scene in scenes:
        if failed.intersection(scene['required_images']):
            scene['covered'] = False
            scene['missing_reasons'].append('download_failed_after_primary_and_mirror')
    covered = {s['scene_id'] for s in scenes if s['covered']}
    gate = coverage_gate(data, covered)
    metadata = [PARQUET, SELECTION, MASK, LOCAL / 'mask3d_scene_index.json',
                LOCAL / 'nyu-visionx__VSI-Bench/README.md']
    metadata += sorted((LOCAL / 'catalog').glob('*.json')) + sorted((LOCAL / 'zip_index').glob('*.json'))
    sources = dict(vsi=dict(repo=VSI_REPO, revision=VSI_REV, configuration='debiased', fallback_to_full=False),
                   images=dict(repo='alexzyqi/GPT4Scene-All', revision=IMAGE_REV, archives=ARCHIVES),
                   annotations=dict(repo='alexzyqi/GPT4Scene-Val-Annotation', revision=ANNOTATION_REV),
                   official_scorer=dict(repo='vision-x-nyu/thinking-in-space', revision=SCORER_REV),
                   files=[dict(path=str(p.resolve()), bytes=p.stat().st_size, sha256=sha(p)) for p in metadata])
    save(OUT / 'source_manifest.json', sources)
    save(OUT / 'asset_manifest.json', dict(images=files, scenes=scenes))
    save(OUT / 'coverage.json', dict(all_scannet_questions=len(data), all_scannet_scenes=len(scenes),
         all_task_counts=dict(Counter(task_group(r['question_type']) for r in data)), gate=gate,
         eligible=[dict(id=r['id'], scene_id=r['scene_name'], question_type=r['question_type'],
                        task=task_group(r['question_type'])) for r in data if r['scene_name'] in covered]))
    total = min(700, gate['questions'])
    test_n = max(0, total - 10)
    # Historical Qwen P images use about 194 visual tokens/frame; deliberately retain more text overhead.
    mean_input_per_question = 135 * 194 + 10 * 200
    expected = total * (mean_input_per_question + 10 * 16 * 10) / 1e6
    upper = total * (135 * 250 + 10 * 1500 + 10 * 256 * 10) / 1e6
    lines = ['# vsi_v1 可行性核对', '',
        f'核对日期：{datetime.now(ZoneInfo("Asia/Hong_Kong")).date()}。模型调用数为 0，模型费用为 ¥0。', '',
        f'使用官方 debiased 配置，数据版本 `{VSI_REV}`。标注共 2,362 行，其中 ScanNet {len(data)} 题、{len(scenes)} 场景；ScanNet 不少于400题，未改用 full。',
        f'输入全部核验并在本地可用：{gate["questions"]} 题、{gate["scenes"]} 场景。八类任务中 {gate["tasks_with_at_least_30"]} 类不少于30题。A段门槛：**{"通过" if gate["passed"] else "未通过"}**。', '',
        '| 任务 | ScanNet 全部 | 输入覆盖 |', '|---|---:|---:|']
    total_counts = Counter(task_group(r['question_type']) for r in data)
    lines += [f'| {t} | {total_counts[t]} | {gate["task_counts"].get(t,0)} |' for t in TASKS]
    lines += ['', '相对方向的 easy/medium/hard 合并为一类；原始子类计数保存在 coverage.json。', '',
        f'需用 {len(required)} 张文件（每场景32帧及1张BEV）。文件清单、原始尺寸、CRC和SHA256见 asset_manifest.json；数据仓库版本、parquet/选帧清单/Mask3D文件的SHA256见 source_manifest.json。',
        '公开 GPT4Scene-Val-Dataset 地址返回 HTTP 401，改用用户指定的公开 GPT4Scene-All；ZIP目录在固定版本重新读取并核对，未下载完整ZIP或VSI视频。', '',
        '缺失场景按完整扫描ID核对，未将 _01/_02 等扫描替换为同一房间的 _00。缺失项如下：', '', '| 场景 | 题数 | 原因 |', '|---|---:|---|']
    lines += [f'| {s["scene_id"]} | {s["questions"]} | {", ".join(s["missing_reasons"])} |' for s in scenes if not s['covered']]
    lines += ['', f'若继续，选入{total}题，其中10题留作试跑、{test_n}题正式测试；10条件共{10*total}个首轮调用（100试跑＋{10*test_n}正式）。',
        f'依据历史512像素图约194视觉token/张、每请求预留200文本token及16输出token，估算约¥{expected:.3f}；按250视觉token/张、1500文本token及256输出token保守估算约¥{upper:.3f}。两者均不含额外重试，实际试跑后重估；本轮含重试预算上限¥40。',
        '单价沿用 factors_v1：输入¥1/百万token，输出¥10/百万token。它是按注册单价的用量估价，不是服务商账单。', '',
        '数据版本说明：该 debiased 集是官方保留的人工设计去偏子集，非自动IBP输出。只做同版本内部配对比较。',
        '覆盖仅证明场景ID及公开输入文件匹配；本任务未下载VSI视频，因此没有逐帧核对两个项目的视频转换过程。', '',
        f'[VSI-Bench 数据卡](https://huggingface.co/datasets/{VSI_REPO}/blob/{VSI_REV}/README.md)；'
        f'[官方评分代码](https://github.com/vision-x-nyu/thinking-in-space/blob/{SCORER_REV}/lmms_eval/tasks/vsibench/utils.py)。']
    text = '\n'.join(lines) + '\n'
    path = OUT / 'FEASIBILITY.md'
    if path.exists() and path.read_text() != text:
        raise ValueError('Existing feasibility report differs')
    if not path.exists():
        path.write_text(text, encoding='utf-8')
    print(json.dumps(gate, ensure_ascii=False), flush=True)
    return 0 if gate['passed'] and not failed else 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, default=8)
    raise SystemExit(prepare(parser.parse_args().workers))
