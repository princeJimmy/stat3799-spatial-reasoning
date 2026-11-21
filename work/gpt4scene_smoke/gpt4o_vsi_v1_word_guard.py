"""Dispatch and price-pilot stop conditions for the English number-word amendment."""
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_live_guard as previous
from gpt4o_vsi_v1_numeric_guard import NumericMonitor
from gpt4o_vsi_v1_word_parser import extended_parser, inspect_answer


def classification(row, cell):
    return inspect_answer(row, cell['question_type'], previous.scoring.options_for(cell))['category']


def invalid_or_truncated(row, cell):
    return row['finish_reason'] == 'length' or classification(row, cell) != 'ok'


class WordMonitor(NumericMonitor):
    def __init__(self, part, all_cells, scheduled, stage_ids, pilot=False):
        super().__init__(part, all_cells, scheduled, stage_ids, pilot)
        self.format_stop = None

    def observe(self, row):
        super().observe(row)  # All attempts, including both probes, count towards cost.
        if (self.format_stop or row['part'] != self.part or row['namespace'] != 'main'
                or row['protocol'] != 'numeric' or row['status'] != 'ok'
                or ('main', row['cell_id']) not in self.stage_ids):
            return
        cell = self.cells[row['cell_id']]
        category = classification(row, cell)
        if category in ('multiword_number', 'range', 'refusal') or (self.pilot and category != 'ok'):
            self.format_stop = dict(category=category, cell_id=row['cell_id'], qid=cell['qid'],
                                    attempt=row['attempt'], finish_reason=row['finish_reason'])

    def evaluate(self):
        if self.first_hit:
            return self.first_hit  # Keep the first stop, including while draining in-flight work.
        hit = super().evaluate()
        if self.format_stop:
            if hit is None:
                hit = dict(reasons=[], part=self.part, received=self.received,
                           invalid_or_truncated=self.invalid, settled_usd=self.settled / 1e9)
            hit['reasons'].append('received_' + self.format_stop['category'])
            hit['offending_response'] = self.format_stop.copy()
            self.first_hit = hit
        return self.first_hit


def pilot_gate(cells, rows, protocol, exposure, remaining):
    result = previous.pilot_gate(cells, rows, protocol, exposure, remaining)
    issues = []
    truncated = 0
    for cell, row in zip(cells, rows, strict=True):
        if row['status'] != 'ok':
            continue
        category = classification(row, cell)
        if category != 'ok':
            issues.append(dict(cell_id=cell['cell_id'], category=category))
        elif row['finish_reason'] == 'length':
            truncated += 1
    result.update(format_issues=issues, invalid_or_truncated=len(issues) + truncated)
    result['checks']['parse'] = not issues and truncated <= 1
    result['passed'] = all(result['checks'].values())
    return result


@contextmanager
def enforce():
    directory = previous.workflow.OUT
    version_stop = directory / 'revision_3/GUARD_STOP.json'
    if version_stop.exists():
        raise previous.GuardStop('Review revision_3/GUARD_STOP.json before dispatch')
    with (extended_parser(), patch.object(previous, 'Monitor', WordMonitor),
          patch.object(previous, 'classify', invalid_or_truncated)):
        try:
            with previous.enforce(), patch.object(previous.workflow, 'pilot_gate', pilot_gate):
                yield
        except previous.GuardStop:
            # The original guard owns the lock, immutable first-hit receipt and dispatch stop.
            stop = directory / 'GUARD_STOP.json'
            if stop.exists() and not version_stop.exists():
                previous.transport._write(version_stop, previous.transport._read(stop))
            raise
