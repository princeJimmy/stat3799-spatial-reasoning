"""Mask3D-only metadata and deterministic sparse-marker selection.

No ScanQA annotation file is opened here. Questions are supplied as plain text
by the caller. Export reads the authors' predicted labels and boxes, retaining
raw box precision and every predicted instance ID.
"""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

from spatial_scoring import singular


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'results/protocol_revision_v2/metadata_sources/GPT4Scene-Val-Annotation_scannet_mask3d_val_attributes.pt'
STRUCTURAL = frozenset(('ceiling', 'floor', 'wall'))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def export_predictions(scene_ids, destination):
    """Export requested predicted scenes without pruning or deduplicating IDs."""
    import torch

    scene_ids = sorted(set(scene_ids))
    if not scene_ids or any(not isinstance(scene, str) for scene in scene_ids):
        raise ValueError('Supply nonempty scene IDs, obtained without reading annotations')
    raw = torch.load(SOURCE, weights_only=True, map_location='cpu')
    scenes = {}
    for scene_id in scene_ids:
        data = raw[scene_id]
        if set(data) != {'objects', 'locs'}:
            raise ValueError(f'Unexpected Mask3D metadata fields for {scene_id}')
        labels = data['objects']
        boxes = data['locs'].tolist()
        if len(boxes) > len(labels) or any(len(box) != 6 for box in boxes):
            raise ValueError(f'Unexpected prediction dimensions for {scene_id}')
        instances = []
        for instance_id, label in enumerate(labels):
            if not isinstance(label, str) or not label.strip():
                raise ValueError(f'Invalid predicted category for {scene_id}/{instance_id}')
            row = dict(id=instance_id, label=label.strip(), center=None, size=None, volume=None)
            if instance_id < len(boxes):
                center, size = boxes[instance_id][:3], boxes[instance_id][3:]
                if any(not math.isfinite(value) for value in (*center, *size)) or any(value < 0 for value in size):
                    raise ValueError(f'Invalid predicted box for {scene_id}/{instance_id}')
                row.update(center=center, size=size, volume=math.prod(size))
            instances.append(row)
        scenes[scene_id] = dict(predicted_instances=len(labels), instances_with_boxes=len(boxes), instances=instances)
    report = dict(source=str(SOURCE), source_sha256=sha256(SOURCE),
                  exporter_sha256=sha256(__file__), box_policy='raw float precision; no deduplication', scenes=scenes)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    return report


def words(text):
    """Use the existing singularizer without adding synonyms or stop-word rules."""
    if not isinstance(text, str):
        raise TypeError('Question and predicted category must be text')
    return tuple(singular(word) for word in re.findall(r'[a-z0-9]+', text.lower()))


def category_matches(question, label):
    question_words, label_words = words(question), words(label)
    if not label_words:
        return False
    full = any(question_words[start:start + len(label_words)] == label_words
               for start in range(len(question_words) - len(label_words) + 1))
    return full or label_words[-1] in question_words


def select_ids(frame_ids, scene, question=None):
    """Select S5 (question=None) or Q5 from recognized IDs in exactly four frames.

    Each instance counts once per frame. Structural classes are removed before
    ranking. Lack of a predicted box is an explicit error, because the source
    has 150 class labels but only 100 boxes and no volume may be invented.
    """
    frames = list(frame_ids)
    if len(frames) != 4:
        raise ValueError('Sparse selection requires the registered four frames')
    instances = {row['id']: row for row in scene['instances']}
    instance_count = scene['predicted_instances']
    if set(instances) != set(range(instance_count)):
        raise ValueError('Prediction export must retain every raw instance ID')
    counts = Counter()
    for frame in frames:
        ids = set(frame)
        if any(type(instance_id) is not int or not 0 <= instance_id < instance_count for instance_id in ids):
            raise ValueError('OCR instance ID is outside the predicted instance range')
        counts.update(ids)
    candidates = []
    excluded_structural = []
    unmatched = []
    for instance_id, frequency in counts.items():
        row = instances[instance_id]
        if row['label'].lower() in STRUCTURAL:
            excluded_structural.append(instance_id)
            continue
        if question is not None and not category_matches(question, row['label']):
            unmatched.append(instance_id)
            continue
        if row['volume'] is None:
            raise ValueError(f'Instance {instance_id} has no predicted box volume')
        if not math.isfinite(row['volume']) or row['volume'] < 0:
            raise ValueError(f'Instance {instance_id} has an invalid predicted box volume')
        candidates.append(dict(id=instance_id, label=row['label'], frames=frequency, volume=row['volume']))
    candidates.sort(key=lambda row: (-row['frames'], -row['volume'], row['id']))
    return dict(ids=[row['id'] for row in candidates[:5]], ranked_candidates=candidates,
                excluded_structural=sorted(excluded_structural), unmatched=sorted(unmatched),
                zero_matches=not candidates, mode='S5' if question is None else 'Q5',
                tie_break='frame frequency descending, raw predicted volume descending, ID ascending')
