"""Account for the separately authorized repeat of the same probe under numeric format."""
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_live_guard as previous


class NumericMonitor(previous.Monitor):
    """Give the original probe its own estimate, preserving both real receipts."""

    def __init__(self, part, all_cells, scheduled, stage_ids, pilot=False):
        scheduled = set(scheduled)
        if part == 'A':
            original_probes = {('original_probe', cid) for ns, cid in scheduled if ns == 'probe'}
            if len(original_probes) != 1:
                raise ValueError('Expected exactly one frozen compatibility question')
            scheduled.update(original_probes)
        super().__init__(part, all_cells, scheduled, stage_ids, pilot)

    def observe(self, record):
        if record['namespace'] == 'probe' and record['protocol'] == 'original':
            # Internal cost/format aggregation only; the on-disk identity stays intact.
            record = dict(record, namespace='original_probe')
        super().observe(record)


@contextmanager
def enforce():
    """Apply revision one's gates to the numeric runner and its authorized repeat probe."""
    with patch.object(previous, 'Monitor', NumericMonitor), previous.enforce():
        yield
