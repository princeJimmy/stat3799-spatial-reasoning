"""Revision 4. Monitor received answers by group without accessing target values."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_live_guard as previous
from gpt4o_vsi_v1_numeric_guard import NumericMonitor
from gpt4o_vsi_v1_word_parser import extended_parser, inspect_answer

flow = previous.workflow
transport = previous.transport
REVISION = 'revision_4'


class AnswerRates:
    def __init__(self, stage, cells):
        self.stage = stage
        self.cells = {c['cell_id']: c for c in cells}
        self.groups = defaultdict(Counter)
        self.terminal = set()
        self.area = {cid for cid, c in self.cells.items()
                     if stage == 'calibration' and c['question_type'] == flow.AREA and c['arm'] == 'R'}
        self.positive_area = set()
        if stage == 'calibration' and len(self.area) != 14:
            raise ValueError('Expected the 14 frozen calibration area cells')

    def observe(self, history):
        """Use the final attempt per cell; retries/inflight do not enter a denominator."""
        row = history[-1]
        cid = row['cell_id']
        if (cid not in self.cells or cid in self.terminal or row['namespace'] != 'main'
                or row['protocol'] != 'numeric' or transport.may_retry(history, 'main')):
            return
        self.terminal.add(cid)
        cell = self.cells[cid]
        group = cell['question_type']
        if self.stage == 'calibration':
            group += '/' + cell['arm']
        counts = self.groups[group]
        if row['status'] != 'ok':
            counts['transport_failure'] += 1
            return
        counts['received'] += 1
        parsed = inspect_answer(row, cell['question_type'], flow.science.options_for(cell))
        if parsed['category'] == 'refusal':
            counts['refused'] += 1
        elif parsed['value'] is None:
            counts['unparseable_excluding_refusal'] += 1
        elif cid in self.area and parsed['value'] > 0:
            self.positive_area.add(cid)
        if row['finish_reason'] == 'length':
            counts['truncated'] += 1

    def snapshot(self):
        keys = ('received', 'refused', 'unparseable_excluding_refusal', 'transport_failure', 'truncated')
        groups = {}
        for group, counts in sorted(self.groups.items()):
            groups[group] = {k: counts[k] for k in keys}
            groups[group]['refused_or_unparseable'] = counts['refused'] + counts['unparseable_excluding_refusal']
        summary = dict(stage=self.stage, terminal=len(self.terminal), planned=len(self.cells), groups=groups)
        if self.stage == 'calibration':
            summary['area_fit'] = dict(planned=len(self.area), positive=len(self.positive_area),
                                       remaining=len(self.area - self.terminal), minimum=10)
        return summary

    def stop_reasons(self):
        snapshot = self.snapshot()
        reasons = ['refused_or_unparseable_over_15pct:' + name for name, g in snapshot['groups'].items()
                   if 100 * g['refused_or_unparseable'] > 15 * g['received']]
        area = snapshot.get('area_fit')
        if area and area['positive'] + area['remaining'] < area['minimum']:
            reasons.append('fewer_than_10_positive_area_estimates_possible')
        return reasons


def stage_name(part, cells):
    splits = {c['split'] for c in cells}
    if part == 'B' and splits == {'dev'}:
        return 'B'
    if part == 'A' and splits == {'dev'}:
        return 'calibration'
    if part == 'A' and splits <= {'h1','h2'} and splits:
        return 'holdouts'
    raise ValueError('Unexpected monitored stage')


def record_pause(reason, ledger):
    path = flow.OUT / REVISION / 'PAUSE_NOTE.md'
    heading = path.read_text() if path.exists() else '# GPT-4o VSI · revision 4 pauses\n'
    total = ledger.snapshot()['total']
    transport._write(path, heading + f"\n{transport.now()} {reason}. Known ${total['known_usd']:.6f}, "
                     f"unknown reserve ${total['unknown_usd']:.6f}, exposure ${total['exposure_usd']:.6f}.\n",
                     replace=True)


@contextmanager
def enforce():
    """Run under the experiment workflow lock; transport keeps its original admission limits."""
    stopped = flow.OUT / REVISION / 'GUARD_STOP.json'
    if stopped.exists():
        raise previous.GuardStop('Review the revision_4/GUARD_STOP.json receipt before dispatch')
    all_cells = flow.inputs.load_cells()
    send, ledger_cls, owner = transport.run_cells, transport.Ledger, transport.own_runner

    def guarded(cells, part, protocol, *, namespace='main', on_checkpoint=None):
        cells = list(cells)
        if protocol != 'numeric' or namespace != 'main':
            raise ValueError('Only frozen main numeric requests are eligible for revision 4')
        stage = stage_name(part, cells)
        rates = AnswerRates(stage, cells)
        scheduled, _ = previous.plans(part, all_cells)
        # NumericMonitor bills this part's actual attempts (with two A probes). Format
        # monitoring is supplied by AnswerRates across all stage inputs, including reused R.
        cost = NumericMonitor(part, all_cells, scheduled, set(), pilot=True)
        first_hit = None

        def check(event):
            nonlocal first_hit
            if first_hit is not None:
                return
            price = cost.evaluate()
            reasons = (price['reasons'][:] if price else []) + rates.stop_reasons()
            if reasons:
                # Stop admission immediately. Normal transport then drains its futures.
                event.set()
                first_hit = dict(at=transport.now(), reasons=reasons, part=part,
                                 answers=rates.snapshot(), cost=price)
                transport._write(stopped, first_hit)

        with owner() as event:
            @contextmanager
            def held_owner():
                yield event

            class WatchedLedger(ledger_cls):
                active = False

                def recover(self):
                    super().recover()
                    for row in self.records.values():
                        cost.observe(row)
                    for history in self.history.values():
                        rates.observe(history)
                    self.active = True
                    check(event)  # Judge the entire recovered snapshot, not a partial replay.

                def settle(self, name, reply):
                    row = super().settle(name, reply)
                    if self.active:
                        cost.observe(row)
                        rates.observe(self.history[row['identity']])
                        check(event)
                    return row

            with patch.object(transport, 'own_runner', held_owner), patch.object(transport, 'Ledger', WatchedLedger):
                try:
                    result = send(cells, part, protocol, namespace=namespace, on_checkpoint=on_checkpoint)
                finally:
                    if first_hit is not None:
                        ledger = ledger_cls()
                        transport._write(stopped.with_name('AFTER_DRAIN.json'),
                                         dict(at=transport.now(), answers=rates.snapshot(), budget=ledger.snapshot()))
                        record_pause('Stopped: ' + ', '.join(first_hit['reasons']), ledger)
                        raise previous.GuardStop('User review required: revision_4/GUARD_STOP.json')
        if len(rates.terminal) != len(cells):
            raise RuntimeError('Terminal answer-rate audit is incomplete')
        flow.save(f'{REVISION}/rates_{stage}.json', rates.snapshot())
        return result

    with extended_parser(), patch.object(transport, 'run_cells', guarded), patch.object(transport, '_pause', record_pause):
        yield
