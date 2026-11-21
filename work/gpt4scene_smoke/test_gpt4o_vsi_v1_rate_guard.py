"""Exercise grouped monitoring and resume with synthetic responses only."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_rate_guard as guard

t = guard.transport
w = guard.flow


def cell(i, task=w.SIZE, arm='R', split='dev'):
    return dict(cell_id=f'{split}_{arm}_{i}', qid=i, split=split, arm=arm, question_type=task,
                prompt='What size?', images=[], image_sha256=[], body_sha256={'numeric':hashlib.sha256(b'{}').hexdigest()})


def api_answer(text='5'):
    return dict(t.empty_result(None), http_status=200, model=t.MODEL, status='ok', answer=text,
                finish_reason='stop', usage=dict(prompt_tokens=8170, completion_tokens=2))


def row(c, text='5', **fields):
    reply = dict(api_answer(text), cell_id=c['cell_id'], qid=c['qid'], protocol='numeric', namespace='main',
                 part='A', attempt=1)
    reply.update(fields)
    return reply


def area_cells():
    return [cell(i, w.AREA) for i in range(14)]


class GroupedRates(unittest.TestCase):
    def test_recovered_snapshot_pools_pilot_and_start_at_once(self):
        areas = area_cells()
        rs = [cell(40+i) for i in range(9)]
        ls = [cell(70+i, arm='RL') for i in range(4)]
        m = guard.AnswerRates('calibration', areas + rs + ls)
        for c in areas[:3] + rs + ls:
            m.observe([row(c, "I can't determine" if c == rs[0] else '5')])
        self.assertEqual(m.stop_reasons(), [])
        groups = m.snapshot()['groups']
        self.assertEqual(groups[w.SIZE+'/R']['received'], 9)
        self.assertEqual(groups[w.SIZE+'/R']['refused'], 1)
        self.assertEqual(groups[w.SIZE+'/RL']['received'], 4)
        self.assertEqual(m.snapshot()['area_fit']['positive'], 3)

    def test_strict_threshold_and_mutually_exclusive_received_categories(self):
        cs = [cell(i,split='h1') for i in range(21)]
        m = guard.AnswerRates('holdouts', cs)
        for i,c in enumerate(cs[:20]):
            text = "I can't tell" if i < 2 else "two point five" if i == 2 else "2"
            m.observe([row(c, text, finish_reason='length' if i in (2,3) else 'stop')])
        self.assertEqual(m.stop_reasons(), [])
        counts = m.snapshot()['groups'][w.SIZE]
        self.assertEqual((counts['refused'],counts['unparseable_excluding_refusal'],counts['truncated']), (2,1,2))
        m.observe([row(cs[-1],'1-2')])
        self.assertEqual(m.stop_reasons(), ['refused_or_unparseable_over_15pct:'+w.SIZE])

    def test_positive_area_gate_and_terminal_transport(self):
        cs = area_cells()
        m = guard.AnswerRates('calibration', cs)
        for c in cs[:4]:
            m.observe([row(c,'0')])
        self.assertFalse(m.stop_reasons())
        retry = row(cs[4],status='transport_failure',http_status=None,retry_class='server')
        m.observe([retry])
        self.assertEqual(m.snapshot()['area_fit']['remaining'],10)
        failure = dict(retry, retry_class=None, attempt=2)
        m.observe([retry, failure])
        self.assertEqual(m.stop_reasons(), ['fewer_than_10_positive_area_estimates_possible'])
        self.assertEqual(m.snapshot()['groups'][w.AREA+'/R']['received'],4)
        self.assertEqual(m.snapshot()['area_fit']['remaining'],9)

    def test_holdouts_are_one_stage_and_b_reuses_only_stage_cells(self):
        cs = [cell(i) for i in range(7)]
        marked = cell(2,arm='M')
        m = guard.AnswerRates('B', cs + [marked])
        for c in cs:
            m.observe([row(c)])
        m.observe([row(cell(2,arm='RL'))])
        m.observe([row(marked,namespace='probe')])
        m.observe([row(marked, "Sorry.", part='B')])
        self.assertEqual(m.snapshot()['groups'][w.SIZE]['received'],8)
        self.assertEqual(m.snapshot()['groups'][w.SIZE]['refused'],1)
        self.assertFalse(m.stop_reasons())
        self.assertEqual(guard.stage_name('A',[cell(1,split='h1'),cell(2,split='h2')]),'holdouts')

    def test_refusal_stop_before_next_dispatch_with_historical_marker_intact(self):
        cs=[cell(i,split='h2') for i in range(4)]
        scheduled={('main',c['cell_id']) for c in cs} | {('probe',cs[0]['cell_id'])}
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            (out/'GUARD_STOP.json').write_text('old refusal stop')
            (out/'PAUSE_NOTE.md').write_text('old pause')
            with (patch.object(t,'OUT',out), patch.object(w,'OUT',out),
                  patch.object(w.inputs,'load_cells',return_value=cs),
                  patch.object(guard.previous,'plans',return_value=(scheduled, set())),
                  patch.object(w.inputs,'body_bytes',return_value=b'{}'),
                  patch.object(t.scanqa,'api_key',return_value='fake'),
                  patch.object(t,'transmit',return_value=api_answer('Sorry.')) as send):
                with self.assertRaises(guard.previous.GuardStop), guard.enforce():
                    t.run_cells(cs,'A','numeric')
                self.assertEqual(send.call_count,1)
                self.assertEqual((out/'GUARD_STOP.json').read_text(),'old refusal stop')
                self.assertEqual((out/'PAUSE_NOTE.md').read_text(),'old pause')
                stop = t._read(out/'revision_4/GUARD_STOP.json')
                self.assertIn('refused_or_unparseable_over_15pct:'+w.SIZE,stop['reasons'])
                self.assertTrue((out/'revision_4/AFTER_DRAIN.json').is_file())
                self.assertTrue((out/'revision_4/PAUSE_NOTE.md').is_file())
                self.assertEqual(t.get_response(cs[0]['cell_id'],'numeric')['answer'],'Sorry.')
                with self.assertRaises(guard.previous.GuardStop), guard.enforce():
                    self.fail('second run must not dispatch')
                self.assertEqual(send.call_count,1)

    def test_resume_refusal_once_and_retry_timeout_in_new_attempt(self):
        cs = [cell(i,split='h1') for i in range(11)]
        schedule = {('main',c['cell_id']) for c in cs} | {('probe',cs[0]['cell_id'])}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'revision_4').mkdir()
            with (patch.object(t,'OUT',out), patch.object(w,'OUT',out),
                  patch.object(w.inputs,'load_cells',return_value=cs),
                  patch.object(guard.previous,'plans',return_value=(schedule,set())),
                  patch.object(w.inputs,'body_bytes',return_value=b'{}'),
                  patch.object(t.scanqa,'api_key',return_value='fake'),
                  patch.object(t,'transmit',return_value=api_answer()) as send):
                ledger=t.Ledger()
                with patch.object(t,'now',return_value='2025-01-01T00:00:00.000+00:00'):
                    for i,c in enumerate(cs):
                        key=t.identity(c['cell_id'],'numeric','main')
                        name=ledger.start(c,key,'A','numeric','main',5000000,100,c['body_sha256']['numeric'])
                        reply = api_answer('Sorry.' if i == 0 else '7')
                        if i == 10:
                            reply = dict(t.empty_result('ConnectTimeout'), retry_class='server')
                        record=ledger.settle(name,reply)
                        if i < 10:
                            t.finish(record)
                refusal = t.get_response(cs[0]['cell_id'],'numeric')
                with guard.enforce():
                    rows=t.run_cells(cs,'A','numeric')
                self.assertEqual(send.call_count,1)
                self.assertEqual(rows[0],refusal)
                self.assertEqual(rows[-1]['attempt'],2)
                saved=t.Ledger()
                self.assertEqual(len(saved.records),12)
                self.assertEqual(saved.snapshot()['parts']['A']['unknown_usd'],0.005)
                rates=t._read(out/'revision_4/rates_holdouts.json')
                self.assertEqual(rates['groups'][w.SIZE]['received'],11)
                self.assertEqual(rates['groups'][w.SIZE]['refused'],1)
