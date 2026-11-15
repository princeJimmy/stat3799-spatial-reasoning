"""Frozen text-template router. This module does not access references or model endpoints."""
import metric_tool_check_v1 as geometry
import metric_tool_check_v2 as metric
import offline_fusion_v1 as fusion
import vsi_objlist_v1_inputs as objlist
import vsi_v2_inputs as vsi

DIST = 'object_abs_distance'
ROOM = 'room_size_estimation'
SIZE = 'object_size_estimation'
TASKS = (DIST, ROOM, SIZE)
ROOM_FACTOR = 0.79724101


def template(question):
    for task in TASKS:
        if geometry.parse_question(question, task) is not None:
            return task
    return 'other'


def list_prompt(question, objects):
    return objlist.block(objects, 'RL') + '\n\n' + vsi.prompt(question)


def corrected(raw, task, coefficient):
    value = fusion.numeric(raw, task)
    return fusion.finite_answer(coefficient * value) if fusion.positive(value) else raw


def route(task, raw, pool=None, size_with_list=None):
    if task == DIST:
        return fusion.instance_predictions(raw, pool)['C1']
    if task == ROOM:
        return fusion.fuse(raw, corrected(raw, task, ROOM_FACTOR), task, pool['unique'], corrected=True)
    if task == SIZE:
        if size_with_list is None:
            raise ValueError('Missing size list response')
        return dict(answer=size_with_list, reason='size_with_list')
    return dict(answer=raw, reason='identity')
