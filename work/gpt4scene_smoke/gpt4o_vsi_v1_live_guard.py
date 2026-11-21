"""Additional stopping rules requested before the first GPT-4o VSI call."""
from collections import Counter
from contextlib import contextmanager
import re
from unittest.mock import patch

import gpt4o_vsi_v1_workflow as workflow
import gpt4o_vsi_v1_transport as transport
import gpt4o_vsi_v1_scoring as scoring


class GuardStop(transport.InterruptedRun):
    """Requires user review before any new dispatch."""


def expected_nanos(cell):
    # Same estimator as the frozen COST_ESTIMATE.md, using integer nanodollars.
    words = re.findall(r"[A-Za-z]+|[0-9]{1,3}|[^\w\s]", cell['prompt'])
    return 2500 * (32 * 255 + len(words) + 8) + 10000 * 2


def classify(row, cell):
    return (row['finish_reason'] == 'length' or bool(scoring.refusal(row)) or
            scoring.parsed(row['answer'], cell['question_type'], row['protocol'], scoring.options_for(cell)) is None)


class Monitor:
    def __init__(self, part, all_cells, scheduled, stage_ids, pilot=False):
        self.part = part
        self.cells = {c['cell_id']: c for c in all_cells}
        self.expected = {k: expected_nanos(v) for k,v in self.cells.items()}
        # Keys distinguish probe from the separately costed R of the same question.
        self.scheduled = scheduled
        self.stage_ids = stage_ids
        self.pilot = pilot
        self.seen = set()
        self.settled = 0
        self.measured = Counter()
        self.measured_n = Counter()
        self.received = self.invalid = 0
        self.first_hit = None

    def observe(self, record):
        if record['part'] != self.part:
            return
        key = (record['namespace'], record['cell_id'])
        self.seen.add(key)
        cell = self.cells[key[1]]
        known = transport.scanqa.cost_nanos(record['usage'])
        self.settled += record['reserve_nanos'] if known is None else known
        if known is not None:
            self.measured[cell['arm']] += known
            self.measured_n[cell['arm']] += 1
        if key in self.stage_ids and record['status']=='ok':
            self.received += 1
            self.invalid += classify(record, cell)

    def evaluate(self):
        matched = sum(self.expected[k] for _,k in self.seen)
        projected = float(self.settled)
        planned = sum(self.expected[k] for _,k in self.scheduled)
        missing = self.scheduled - self.seen
        for _,k in missing:
            arm=self.cells[k]['arm']
            projected += self.measured[arm]/self.measured_n[arm] if self.measured_n[arm] else self.expected[k]
        reasons=[]
        if 5*self.settled > 6*matched:
            reasons.append('settled_exposure_over_120pct_of_matched_estimate')
        if len(self.seen)>=10 and projected>planned*1.2:
            reasons.append('projected_part_cost_over_120pct_of_offline_estimate')
        if not self.pilot and self.received>=10 and 10*self.invalid>self.received:
            reasons.append('invalid_or_truncated_over_10pct_received')
        if reasons and self.first_hit is None:
            self.first_hit=dict(reasons=reasons,part=self.part,dispatched_unique_settled=len(self.seen),
                                received=self.received,invalid_or_truncated=self.invalid,
                                settled_usd=self.settled/1e9,matched_estimate_usd=matched/1e9,
                                estimated_part_usd=planned/1e9,projected_part_usd=projected/1e9)
        return self.first_hit


def pilot_gate(*args, **kwargs):
    receipt = workflow_orig_gate(*args, **kwargs)
    receipt['use_fallback']=False
    return receipt


workflow_orig_gate = workflow.pilot_gate


def plans(part, cells):
    probe, pilot, cal, formal, numbering = workflow.subset(cells)
    if part=='A':
        file = workflow.OUT/'calibration_values.json'
        if file.exists() and not workflow.read(file.name)['enable_size_list']:
            formal=[c for c in formal if c['arm']=='R']
        scheduled={('main',c['cell_id']) for c in cal+formal} | {('probe',probe['cell_id'])}
    else:
        already={c['cell_id'] for c in cal}
        scheduled={('main',c['cell_id']) for c in numbering if c['cell_id'] not in already}
    return scheduled, {c['cell_id'] for c in pilot}


@contextmanager
def enforce():
    """Apply around workflow.execute() in the live launcher, in its exclusive lock."""
    stopped=workflow.OUT/'GUARD_STOP.json'
    if stopped.exists():
        raise GuardStop('Review the existing GUARD_STOP.json before continuing')
    source=workflow.inputs.load_cells()
    normal_run=transport.run_cells
    normal_ledger=transport.Ledger
    normal_owner=transport.own_runner

    def guarded(rows,part,protocol,*,namespace='main',on_checkpoint=None):
        rows=list(rows)
        scheduled,pilot=plans(part,source)
        ids={c['cell_id'] for c in rows}
        is_pilot=ids==pilot
        monitor=Monitor(part,source,scheduled,{(namespace,i) for i in ids},is_pilot)
        dispatch_stop=[]
        def stop_if_needed():
            hit=monitor.evaluate()
            if hit:
                if not stopped.exists():
                    transport._write(stopped,dict(at=transport.now(),**hit))
                dispatch_stop[0].set()

        @contextmanager
        def own():
            with normal_owner() as event:
                dispatch_stop.append(event)
                yield event

        class WatchedLedger(normal_ledger):
            active=False
            def recover(self):
                super().recover()
                for row in self.records.values():
                    monitor.observe(row)
                self.active=True
                stop_if_needed()

            def settle(self, name, result):
                row=super().settle(name,result)
                if self.active:
                    monitor.observe(row)
                    stop_if_needed()
                return row

        with patch.object(transport,'own_runner',own),patch.object(transport,'Ledger',WatchedLedger):
            try:
                results=normal_run(rows,part,protocol,namespace=namespace,on_checkpoint=on_checkpoint)
            finally:
                if monitor.first_hit:
                    transport._pause('User review: '+', '.join(monitor.first_hit['reasons']),normal_ledger())
                    raise GuardStop('User review required: see GUARD_STOP.json')
        return results

    with patch.object(transport,'run_cells',guarded),patch.object(workflow,'pilot_gate',pilot_gate):
        yield
