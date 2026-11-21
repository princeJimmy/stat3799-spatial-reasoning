"""Revision six. Check known usage and connection timeouts against the frozen gates."""
from collections import deque
from contextlib import contextmanager
from unittest.mock import patch

import gpt4o_vsi_v1_v5_guard as v5


prior = v5.prior
flow, transport = prior.flow, prior.transport
REVISION = 'revision_6'
WINDOW_SIZE = 50


def connection_windows(starts, records):
    """Evaluate all dispatch-order windows, including retries and unresolved attempts."""
    ordered = sorted(starts, key=lambda name: (starts[name]['started_at'], name))
    timeouts = {name for name, row in records.items()
                if row['http_status'] is None and row['error'] == 'ConnectTimeout'}
    window = deque()
    count = peak = 0
    first = None
    for last, name in enumerate(ordered, 1):
        window.append(name)
        count += name in timeouts
        if len(window) > WINDOW_SIZE:
            count -= window.popleft() in timeouts
        if len(window) == WINDOW_SIZE:
            peak = max(peak, count)
            if count > 5 and first is None:
                first = dict(first_index=last-WINDOW_SIZE+1, last_index=last,
                             first_started_at=starts[window[0]]['started_at'],
                             last_started_at=starts[name]['started_at'], attempts=list(window),
                             connection_timeouts=[key for key in window if key in timeouts],
                             unsettled=[key for key in window if key not in records])
    return dict(attempt_count=len(ordered), window_count=max(0,len(ordered)-WINDOW_SIZE+1),
                max_connect_timeouts=peak if len(ordered)>=WINDOW_SIZE else None,
                connect_timeouts=len(timeouts), first_violation=first)


class KnownCost(prior.NumericMonitor):
    def observe(self, record):
        # This is a monitor-local copy. Ledger reservations and all cap checks remain intact.
        super().observe(dict(record, reserve_nanos=0))

    def snapshot(self):
        matched = sum(self.expected[k] for _, k in self.seen)
        return dict(matched_cells=len(self.seen), known_usd=self.settled / 1e9,
                    matched_estimate_usd=matched / 1e9, exceeded=5 * self.settled > 6 * matched)


def record_pause(reason, ledger):
    path = flow.OUT / REVISION / 'PAUSE_NOTE.md'
    text = path.read_text() if path.exists() else '# GPT-4o VSI · revision 6 pauses\n'
    total = ledger.snapshot()['total']
    text += (f"\n{transport.now()} {reason}. Known ${total['known_usd']:.7f}, "
             f"unknown reserve ${total['unknown_usd']:.7f}, inflight reserve ${total['inflight_usd']:.7f}, "
             f"exposure ${total['exposure_usd']:.7f}.\n")
    transport._write(path, text, replace=True)


@contextmanager
def enforce():
    stopped = flow.OUT / REVISION / 'GUARD_STOP.json'
    if stopped.exists():
        raise prior.previous.GuardStop('Review revision_6/GUARD_STOP.json before dispatch')
    all_cells = flow.inputs.load_cells()
    send, ledger_cls, owner = transport.run_cells, transport.Ledger, transport.own_runner

    def guarded(cells, part, protocol, *, namespace='main', on_checkpoint=None):
        cells = list(cells)
        if protocol != 'numeric' or namespace != 'main':
            raise ValueError('Expected frozen main numeric requests')
        stage = prior.stage_name(part, cells)
        rates = v5.AnswerRates(stage, cells)
        scheduled, _ = prior.previous.plans(part, all_cells)
        cost = KnownCost(part, all_cells, scheduled, set(), pilot=True)
        hit = None
        with owner() as event:
            def check(ledger):
                nonlocal hit
                if hit is not None:
                    return
                price = cost.snapshot()
                windows = connection_windows(ledger.starts, ledger.records)
                reasons = rates.stop_reasons()
                if price['exceeded']:
                    reasons.append('known_cost_over_120pct_of_matched_estimate')
                if windows['first_violation'] is not None:
                    reasons.append('connect_timeouts_over_10pct_in_50_consecutive_attempts')
                if reasons:
                    event.set()
                    hit = dict(at=transport.now(), reasons=reasons, stage=stage, part=part,
                               answers=rates.snapshot(), cost=price, windows=windows, budget=ledger.snapshot())
                    transport._write(stopped, hit)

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
                    check(self)

                def start(self, *args, **kwargs):
                    name = super().start(*args, **kwargs)
                    # A sixth known timeout in 49 starts can cross the threshold on
                    # admitting start 50 even before that last attempt returns.
                    check(self)
                    return name

                def settle(self, name, reply):
                    row = super().settle(name, reply)
                    if self.active:
                        cost.observe(row)
                        rates.observe(self.history[row['identity']])
                        check(self)
                    return row

            with patch.object(transport, 'own_runner', held_owner), patch.object(transport, 'Ledger', WatchedLedger):
                try:
                    result = send(cells, part, protocol, namespace=namespace, on_checkpoint=on_checkpoint)
                finally:
                    if hit is not None:
                        ledger = ledger_cls()
                        transport._write(stopped.with_name('AFTER_DRAIN.json'),
                                         dict(at=transport.now(), answers=rates.snapshot(), cost=cost.snapshot(),
                                              windows=connection_windows(ledger.starts,ledger.records),
                                              budget=ledger.snapshot()))
                        record_pause('Stopped: ' + ', '.join(hit['reasons']), ledger)
                        raise prior.previous.GuardStop('Review revision_6/GUARD_STOP.json before dispatch')
        if len(rates.terminal) != len(cells):
            raise ValueError('Incomplete terminal answer-rate audit')
        flow.save(f'{REVISION}/rates_{stage}.json',rates.snapshot())
        return result

    with (prior.extended_parser(), patch.object(transport, 'run_cells', guarded),
          patch.object(transport, '_pause', record_pause)):
        yield
