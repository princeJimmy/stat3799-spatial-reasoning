import hashlib
import json
import os
import signal
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import gpt4o_vsi_v1_transport as t


def body(cell, protocol):
    return f"{cell['cell_id']} {protocol}".encode()


def cell(name, qid=1):
    row = dict(cell_id=name, qid=qid, images=[], image_sha256=[], prompt='sample')
    row['body_sha256'] = {k: hashlib.sha256(body(row, k)).hexdigest() for k in ('original','numeric')}
    return row


def success():
    return dict(t.empty_result(None), status='ok', answer='12', finish_reason='stop',
                model=t.MODEL, system_fingerprint='fp_test', http_status=200, response_id='fake',
                usage=dict(prompt_tokens=1000,completion_tokens=2,prompt_tokens_details={'cached_tokens':500}))


class TransportTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        for p in [patch.object(t,'OUT',Path(temporary.name)), patch.object(t.scanqa,'api_key',return_value='test-only'),
                  patch.dict(sys.modules,{'gpt4o_vsi_v1_inputs':types.SimpleNamespace(body_bytes=body)}),
                  patch.object(t.requests,'post',side_effect=AssertionError('Network forbidden by test'))]:
            p.start()
            self.addCleanup(p.stop)

    def test_cross_stage_resume_and_new_protocol(self):
        with patch.object(t,'transmit',side_effect=lambda *_:success()) as send:
            r=t.run_cells([cell('dev1')],'A','original')[0]
            t.run_cells([cell('dev1')],'B','original')
            t.run_cells([cell('dev1')],'A','numeric')
        self.assertEqual(send.call_count,2)
        self.assertEqual(r['usage']['prompt_tokens_details']['cached_tokens'],500)
        ledger=t.ledger_snapshot()
        self.assertAlmostEqual(ledger['parts']['A']['known_usd'],.00504)
        self.assertEqual(ledger['parts']['B']['attempt_count'],0)
        self.assertEqual(ledger['total']['inflight_usd'],0)

    def test_response_preserves_usage_headers_refusal_but_never_credentials(self):
        key='test'+'-local-secret'
        payload={'model':t.MODEL,'choices':[{'message':{'content':None,'refusal':'Unable to answer'},'finish_reason':'stop'}],
                 'usage':{'prompt_tokens':0,'completion_tokens':12,'prompt_tokens_details':{'cached_tokens':0}}}
        reply=types.SimpleNamespace(status_code=200,text=json.dumps(payload),
                                    headers={'X-Ratelimit-Limit-Tokens':'10000','X-Secret':key,
                                             'X-Ratelimit-Example':key})
        with patch.object(t.requests,'post',return_value=reply) as post:
            record=t.transmit(b'{}',key)
        self.assertEqual(record['status'],'ok')
        self.assertEqual(record['refusal'],'Unable to answer')
        self.assertEqual(record['answer'],'')
        self.assertNotIn(key,json.dumps(record))
        self.assertEqual(record['ratelimit_headers']['x-ratelimit-limit-tokens'],'10000')
        self.assertEqual(post.call_args.kwargs['timeout'],(20,180))
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_rate_deadline_and_dynamic_concurrency(self):
        p=t.Pacer()
        self.assertEqual(p.workers,1)
        r=dict(success(),ratelimit_headers={'x-ratelimit-limit-tokens':'50000','x-ratelimit-remaining-tokens':'40800',
               'x-ratelimit-reset-tokens':'1200ms','x-ratelimit-limit-requests':'200'},rate_estimate_tokens=9000)
        for i in range(8):p.observe(r,100.,[])
        self.assertEqual(p.workers,4)
        limited=dict(r,http_status=429,status='transport_failure',retry_class='rate',retry_after='17',attempt=1)
        p.observe(limited,101.,[])
        self.assertEqual(p.workers,1)
        self.assertEqual(p.delay(103.,9000),15.)
        p=PacerForMinute({'tokens':18000})
        p.dispatch(10.,9000)
        p.dispatch(11.,9000)
        self.assertEqual(p.delay(12.,1),58.)
        self.assertEqual(p.delay(70.,9000),0.)
        self.assertAlmostEqual(t.reset_seconds('1m3.5s'),63.5)

    def test_retry_limits_count_initial_and_stop_single_probe(self):
        rec=dict(t.empty_result('timed out'),retry_class='server')
        self.assertTrue(t.may_retry([rec]*6,'main'))
        self.assertFalse(t.may_retry([rec]*7,'main'))
        rate=dict(rec,http_status=429,retry_class='rate',retry_after='4',attempt=1)
        self.assertTrue(t.may_retry([rate]*8,'main'))
        self.assertFalse(t.may_retry([rate]*9,'main'))
        self.assertEqual(t.retry_delay(rate),4.)
        with patch.object(t,'transmit',return_value=rate) as send:
            r=t.run_cells([cell('probe1')],'A','original',namespace='probe')
        self.assertEqual(r[0]['status'],'transport_failure')
        self.assertEqual(send.call_count,1)
        self.assertGreater(t.ledger_snapshot()['parts']['A']['unknown_usd'],0)

    def test_mixed_retry_and_recover_settled_response(self):
        failure=dict(t.empty_result('timeout'),retry_class='server')
        with patch.object(t,'transmit',side_effect=[failure,success()]),patch.object(t,'retry_delay',return_value=0.):
            records=t.run_cells([cell('c1')],'B','original')
        self.assertEqual(records[0]['attempts'],2)
        path=t.OUT/'runtime/responses/main__original__c1.json'
        path.unlink()
        with patch.object(t,'transmit',side_effect=AssertionError('duplicate')):
            records=t.run_cells([cell('c1')],'B','original')
        self.assertEqual(records[0]['attempts'],2)
        self.assertGreater(t.ledger_snapshot()['parts']['B']['unknown_usd'],0)

    def test_orphan_saved_unknown_and_never_redispatched(self):
        ledger=t.Ledger()
        c=cell('interrupted')
        key=t.identity(c['cell_id'],'original','main')
        start=ledger.start(c,key,'A','original','main',1000000,20,c['body_sha256']['original'])
        with patch.object(t,'transmit',side_effect=AssertionError('orphan was reissued')):
            result=t.run_cells([c],'A','original')[0]
        self.assertEqual(result['error'],'unknown_completion')
        self.assertEqual(result['status'],'transport_failure')
        self.assertTrue((t.OUT/'runtime/interruptions'/f'{start}.json').exists())
        self.assertEqual(t.ledger_snapshot()['total']['unknown_usd'],.001)

    def test_budget_cap_stops_before_dispatch_and_writes_note(self):
        with patch.dict(t.CAPS,A=1),patch.object(t,'transmit',side_effect=AssertionError('over budget')):
            with self.assertRaises(t.BudgetStop):
                t.run_cells([cell('over')],'A','original')
        self.assertTrue((t.OUT/'PAUSE_NOTE.md').exists())
        self.assertEqual(t.ledger_snapshot()['total']['attempt_count'],0)

    def test_soft_stop_keeps_first_reply_and_resumes_next_cell(self):
        def request_then_signal(*_):
            os.kill(os.getpid(), signal.SIGTERM)
            return success()

        cells = [cell('first'), cell('second', 2)]
        with patch.object(t, 'transmit', side_effect=request_then_signal):
            with self.assertRaises(t.InterruptedRun):
                t.run_cells(cells, 'A', 'original')
        self.assertIsNotNone(t.get_response('first', 'original'))
        self.assertIsNone(t.get_response('second', 'original'))
        with patch.object(t, 'transmit', return_value=success()) as send:
            got = t.run_cells(cells, 'A', 'original')
        self.assertEqual(send.call_count, 1)
        self.assertEqual([v['cell_id'] for v in got], ['first', 'second'])

    def test_equality_to_cap_stops_and_commits_the_final_reply(self):
        price = t.scanqa.cost_nanos(success()['usage'])
        with patch.dict(t.CAPS, A=price), patch.object(t, 'reserve_tokens', return_value=(price, 1000)):
            with patch.object(t, 'transmit', return_value=success()) as send:
                with self.assertRaises(t.BudgetStop):
                    t.run_cells([cell('paid'), cell('unsent')], 'A', 'original')
        self.assertEqual(send.call_count, 1)
        self.assertIsNotNone(t.get_response('paid', 'original'))
        self.assertIsNone(t.get_response('unsent', 'original'))
        self.assertTrue((t.OUT/'PAUSE_NOTE.md').exists())

    def test_individual_token_limit_pauses_without_spending_all_retries(self):
        problem = dict(t.empty_result('Request too large on tokens per min (TPM): Limit 8,000, Requested 8,999.'),
                       http_status=429,retry_class='rate',retry_after='1')
        self.assertTrue(t.explicit_tpm_shortfall(problem))
        self.assertFalse(t.explicit_tpm_shortfall(dict(problem,error='Limit 8,000, Used 7,900, Requested 9 TPM')))
        with patch.object(t, 'transmit', return_value=problem) as send:
            with self.assertRaises(t.RateLimitStop):
                t.run_cells([cell('oversize')], 'A', 'original')
        self.assertEqual(send.call_count, 1)
        self.assertEqual(t.ledger_snapshot()['total']['attempt_count'], 1)
        self.assertIsNone(t.get_response('oversize', 'original'))

    def test_worker_exception_drains_the_other_inflight_reply(self):
        def send(raw, _):
            if raw.startswith(b'broken'):
                raise ValueError('synthetic decode failure')
            return dict(success(), ratelimit_headers={'x-ratelimit-limit-tokens':'100000',
                             'x-ratelimit-limit-requests':'100','x-ratelimit-remaining-tokens':'99000'})

        with patch.object(t, 'transmit', side_effect=send):
            with self.assertRaises(t.InterruptedRun):
                t.run_cells([cell('first'), cell('broken'), cell('also_sent')], 'A', 'original')
        self.assertEqual(t.get_response('broken', 'original')['error'], 'unknown_completion_ValueError')
        self.assertEqual(t.get_response('also_sent', 'original')['status'], 'ok')
        self.assertEqual(t.ledger_snapshot()['total']['inflight_usd'], 0.)

    def test_body_mutation_stops_before_writing_dispatch(self):
        c=cell('bad')
        c['body_sha256']['original']='0'*64
        with self.assertRaisesRegex(RuntimeError,'SHA256'):
            t.run_cells([c],'A','original')
        self.assertEqual(t.ledger_snapshot()['total']['attempt_count'],0)


def PacerForMinute(limits):
    pacer=t.Pacer()
    pacer.limits=limits
    return pacer
