"""Render the five previously selected development questions for sparse_v1."""
import hashlib
import json
from pathlib import Path

import cv2

import marker_removal
import run
import sparse_v1_ocr as ocr
import sparse_v1_render as renderer
from sparse_v1_predictions import select_ids


ROOT, OUT = renderer.ROOT, renderer.OUT
DEV = ROOT / 'results/improve_v1'
PILOT = ROOT / 'results/gpt4o_v1/pilot_request_plan.json'


def main():
    output = OUT / 'dev_render_manifest.json'
    if output.exists() or (OUT / 'dev_rendered').exists():
        raise FileExistsError('Development rendering artifacts already exist')
    if renderer.sha(PILOT) != renderer.read(PILOT.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Historical development pilot plan checksum differs')
    plan = renderer.read(PILOT)
    cases = [row for row in plan['cells'] if row['config'] == 'M_N_4']
    controls = {(row['scene_id'], str(row['qid'])): row for row in plan['cells'] if row['config'] == 'U_N_4'}
    if len(cases) != 5 or len({(row['scene_id'], str(row['qid'])) for row in cases}) != 5:
        raise ValueError('Expected the same five distinct development questions')
    scene_images = renderer.read(DEV / 'input_manifest.json')
    if renderer.sha(DEV / 'input_manifest.json') != renderer.read(DEV / 'frozen_hashes.json')['input_manifest.json']:
        raise ValueError('Frozen development image manifest changed')
    metadata = renderer.read(OUT / 'mask3d_predictions.json')['scenes']
    templates = ocr.load_templates()
    questions, frames, image_hashes = [], [], {}
    suffix = renderer.baseline_v1.prompt({'prompt': ''}, 'P')
    for case in cases:
        scene_id, qid = case['scene_id'], case['qid']
        if not case['prompt'].endswith(suffix):
            raise ValueError('Unexpected historical development prompt')
        question = case['prompt'][:-len(suffix)]
        entry = scene_images[scene_id]
        marked_paths = run.select_frames(entry['P'][1:], 4)
        if marked_paths != case['images'] or case['image_sha256'] != [renderer.sha(p) for p in marked_paths]:
            raise ValueError('Historical four development frames differ')
        source_paths = [(DEV / 'assets' / entry['P_original_images'][entry['P'].index(path)]).resolve()
                        for path in marked_paths]
        records, originals, cleaned = [], [], []
        for source in source_paths:
            record = ocr.detect_frame(source, templates, instance_count=metadata[scene_id]['predicted_instances'])
            original = cv2.imread(str(source))
            clean, _ = marker_removal.remove(original)
            records.append(record)
            originals.append(original)
            cleaned.append(clean)
            frames.append(dict(scene_id=scene_id, **record))
        ids = [[m['id'] for m in frame['singles'] if m['status'] == 'recognized' and m.get('in_bounds')]
               for frame in records]
        selections = {'S5_4': select_ids(ids, metadata[scene_id]),
                      'Q5_4': select_ids(ids, metadata[scene_id], question)}
        digest = hashlib.sha256(question.encode()).hexdigest()
        result = dict(scene_id=scene_id, qid=qid, question=question, prompt=case['prompt'], question_sha256=digest,
                      M_N_4=dict(images=marked_paths, retained_counts=[len(frame['singles']) for frame in records],
                                 cluster_counts=[len(frame['clusters']) for frame in records]))
        for condition, selected in selections.items():
            info = dict(images=[], retained_counts=[], selected_ids=selected['ids'])
            if condition == 'Q5_4':
                info['matched'] = bool(selected['ids'])
            for index, (original, clean, frame, source) in enumerate(zip(originals, cleaned, records, source_paths, strict=True)):
                rendered, restored = renderer.render_frame_bgr(original, clean, frame['singles'], selected['ids'])
                destination = OUT / 'dev_rendered' / condition / scene_id / digest / source.name
                image_hashes[str(destination)] = renderer.save_render(renderer.image_from_bgr(rendered), destination)
                if condition == 'Q5_4' and not selected['ids']:
                    expected = controls[(scene_id, str(qid))]['image_sha256'][index]
                    if image_hashes[str(destination)] != expected:
                        raise ValueError('Empty development Q5 differs from historical U_N_4')
                info['images'].append(str(destination))
                info['retained_counts'].append(len(restored))
            result[condition] = info
        questions.append(result)
    sources = [Path(__file__).resolve(), PILOT, PILOT.with_suffix('.sha256.json'),
               DEV / 'input_manifest.json', DEV / 'frozen_hashes.json', OUT / 'mask3d_predictions.json',
               OUT / 'template_candidates.json', OUT / 'template_labels.json',
               ROOT / 'sparse_v1_render.py', ROOT / 'sparse_v1_ocr.py', ROOT / 'sparse_v1_predictions.py']
    label_ids = {index for ids in renderer.read(OUT / 'template_labels.json').values() for index in ids}
    candidates = {row['candidate_id']: row for row in renderer.read(OUT / 'template_candidates.json')}
    sources.extend(Path(candidates[index]['glyph']) for index in sorted(label_ids))
    manifest = dict(questions=questions, images=image_hashes, frames=frames,
                    sources={str(path): renderer.sha(path) for path in sources},
                    note='Same five development questions as GPT-4o pilot; no reference annotations used')
    renderer.write_new(output, manifest)
    print(json.dumps(dict(questions=len(questions), images=len(image_hashes)), ensure_ascii=False))
    return manifest


if __name__ == '__main__':
    main()
