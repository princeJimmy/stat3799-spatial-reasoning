"""Unchanged registered scoring; only report the amended budget and execution metadata."""
import importlib.util
from types import SimpleNamespace

import vsi_objlist_v1_inputs as i
import vsi_objlist_v1_runtime as r
import vsi_objlist_v1_amended as amendment


def amended_text(path, content):
    if path == i.OUT / 'README.md':
        content = content.replace('/¥38。', '/¥48。')
        content += ('\n按AMENDMENT.md将预算提高至¥48，并恢复阶段2；两个阶段使用合并队列、总并发6（大量429降4）。'
                    '题目、条件、假设、评分及统计方法均未改变，修订前未评分。\n')
    i.text(path, content)


def analyze():
    amendment.load_queue(False)
    if not (i.OUT / 'RUN_CLOSED.json').exists() or not r.terminal(i.load_plan('test', False)):
        raise ValueError('All formal cells must terminate and the run must close before scoring')
    spec = importlib.util.spec_from_file_location('_vsi_objlist_original_analysis', i.ROOT / 'vsi_objlist_v1_analysis.py')
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    original.i = SimpleNamespace(**{**vars(i), 'text': amended_text})
    return original.analyze()


if __name__ == '__main__':
    analyze()
