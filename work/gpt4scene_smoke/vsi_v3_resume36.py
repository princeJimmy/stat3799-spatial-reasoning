"""User-approved budget amendment; preserve every original v3 source and record.

Only the gate/accounting configuration changes. The original request cells,
HTTP/retry engine, model, scorer and statistical analysis are reused unchanged.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

import vsi_v3_inputs as i
import vsi_v3_runtime as r
import vsi_v3_workflow as w

ROOT, OUT, PRIVATE = i.ROOT, i.OUT, r.PRIVATE
HARD_LIMIT_MICROCNY = 36_000_000
PILOT_USAGE_LIMIT_MICROCNY = 30_000_000
RELEASED_PROBE_RESERVE_MICROCNY = 0  # Billing detail is delayed; not verified zero.
FREEZE = OUT / 'AMENDMENT_FREEZE.json'
GATE = OUT / 'pilot_gate_amended.json'
ORIGINAL_LOAD_PLAN = i.load_plan
ORIGINAL_CONFIGURE = r.configure
ORIGINAL_REQUIRE = r.require_preregistered
ORIGINAL_READ = r.base.read
INSTALLED = False


def now():
    return datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat()


def gate_value(old_gate, ledger):
    """No new call or score: project from the existing pilot's reported usage."""
    projected = round(old_gate['projected_test_cny'] * 1e6)
    known = round(ledger['total_known_usage_cny'] * 1e6)
    return dict(
        passed=old_gate['invalid_rate'] <= .05 and projected + known <= PILOT_USAGE_LIMIT_MICROCNY,
        amendment='AMENDMENT.md', invalid=old_gate['invalid'], total=old_gate['total'],
        invalid_rate=old_gate['invalid_rate'], invalid_cells=old_gate['invalid_cells'],
        projected_test_cny=projected / 1e6, prior_and_pilot_known_cny=known / 1e6,
        projected_total_known_usage_cny=(projected + known) / 1e6,
        threshold_cny=PILOT_USAGE_LIMIT_MICROCNY / 1e6,
        retained_unknown_cny=ledger['total_unknown_reserve_cny'],
        hard_limit_cny=HARD_LIMIT_MICROCNY / 1e6,
        cost_gate_basis='reported usage only; unknown reserves still count toward hard limit',
        parsing_gate_unchanged=True, conditions=old_gate['conditions'])


def freeze():
    for stage in ('pilot', 'test'):
        ORIGINAL_LOAD_PLAN(stage)
    if any(PRIVATE.joinpath('attempt_starts').glob('test_*.json')):
        raise ValueError('Amendment must freeze before formal dispatch')
    if any(r.engine.state(c) != 'ok' for c in ORIGINAL_LOAD_PLAN('pilot', False)['cells']):
        raise ValueError('All original pilot cells must have returned')
    old_gate = i.read(OUT / 'pilot_gate.json')
    ledger = i.read(PRIVATE / 'budget_ledger.json')
    # Retain byte-identical mutable summaries before the resume changes them.
    snapshot = OUT / 'before_budget_amendment'
    for name in ('budget_ledger.json', 'checkpoint.json', 'request_index.json'):
        src = OUT / 'runtime' / name
        if src.exists():
            dst = snapshot / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists() and dst.read_bytes() != src.read_bytes():
                raise ValueError('Existing pre-resume snapshot differs')
            if not dst.exists():
                with dst.open('xb') as f:
                    f.write(src.read_bytes())
    archive = OUT / 'README_PILOT_STOP.md'
    if archive.exists() and archive.read_bytes() != (OUT / 'README.md').read_bytes():
        raise ValueError('Pilot README archive differs')
    if not archive.exists():
        with archive.open('xb') as f:
            f.write((OUT / 'README.md').read_bytes())
    gate = gate_value(old_gate, ledger)
    i.save(GATE, gate)
    paths = [Path(__file__).resolve(), ROOT / 'test_vsi_v3_resume36.py',
             OUT / 'AMENDMENT.md', OUT / 'BILLING_CHECK.md', OUT / 'billing_check.json',
             GATE, OUT / 'pilot_gate.json', OUT / 'PILOT.md', OUT / 'PILOT_FINAL_STATUS.json', archive]
    paths += list(snapshot.glob('*.json'))
    for directory in (OUT / 'runtime', PRIVATE):
        for folder in ('attempt_starts', 'attempts', 'responses'):
            paths += list((directory / folder).glob('pilot_*.json'))
    for stage in ('pilot', 'test'):
        paths += [OUT / f'{stage}_request_plan.json', OUT / f'{stage}_request_plan.sha256.json']
    manifest = dict(at=now(), hard_limit_microcny=HARD_LIMIT_MICROCNY,
                    pilot_usage_limit_microcny=PILOT_USAGE_LIMIT_MICROCNY,
                    released_probe_reserve_microcny=RELEASED_PROBE_RESERVE_MICROCNY,
                    original_preregistration_sha256=i.sha(OUT / 'PREREGISTRATION.md'),
                    sources={str(p): i.sha(p) for p in paths},
                    scientific_inputs_and_analysis='unchanged; original freeze still verified',
                    formal_requests_at_amendment=0, scoring_seen=False)
    i.save(FREEZE, manifest)
    i.save(FREEZE.with_suffix('.sha256.json'), dict(sha256=i.sha(FREEZE)))
    print(gate, flush=True)


def verify():
    if i.sha(FREEZE) != i.read(FREEZE.with_suffix('.sha256.json'))['sha256']:
        raise ValueError('Amendment freeze changed')
    manifest = i.read(FREEZE)
    expected = (HARD_LIMIT_MICROCNY, PILOT_USAGE_LIMIT_MICROCNY, RELEASED_PROBE_RESERVE_MICROCNY)
    actual = tuple(manifest[k] for k in ('hard_limit_microcny', 'pilot_usage_limit_microcny',
                                       'released_probe_reserve_microcny'))
    if expected != actual:
        raise ValueError('Amendment limits changed')
    for path, digest in manifest['sources'].items():
        if i.sha(path) != digest:
            raise ValueError('Amendment source or prior pilot changed: ' + path)
    if i.sha(OUT / 'PREREGISTRATION.md') != manifest['original_preregistration_sha256']:
        raise ValueError('Original preregistration changed')
    gate = i.read(GATE)
    expected_gate = gate_value(i.read(OUT / 'pilot_gate.json'),
                               i.read(OUT / 'before_budget_amendment/budget_ledger.json'))
    if gate != expected_gate or not gate['passed']:
        raise ValueError('Amended pilot gate does not pass or differs')
    return manifest


def require_amended():
    ORIGINAL_REQUIRE()
    verify()
    for path in (OUT / 'AMENDMENT.md', FREEZE, FREEZE.with_suffix('.sha256.json')):
        for revision in ('HEAD', 'origin/main'):
            body = subprocess.check_output(['git', 'show', f'{revision}:./results/vsi_v3/{path.name}'], cwd=ROOT)
            if body != path.read_bytes():
                raise ValueError('Budget amendment not committed and pushed')


def amended_load_plan(stage, verify_images=True):
    plan = ORIGINAL_LOAD_PLAN(stage, verify_images)
    manifest = verify()
    sources = dict(plan['sources'], **manifest['sources'])
    for path in (FREEZE, FREEZE.with_suffix('.sha256.json')):
        sources[str(path)] = i.sha(path)
    # Cell bytes and hashes stay identical. Extra sources extend, not replace,
    # the old source checks; hard limit is configured only in the runtime.
    return dict(plan, sources=sources)


def amended_read(path):
    # The old false gate is retained. Redirect only this authorized decision,
    # rather than editing the old result or weakening the engine's gate check.
    if Path(path) == OUT / 'pilot_gate.json':
        verify()
        return ORIGINAL_READ(GATE)
    return ORIGINAL_READ(path)


class AmendedClient(r.Client):
    def budget_snapshot(self):
        return dict(super().budget_snapshot(), budget_cny=HARD_LIMIT_MICROCNY / 1e6,
                    budget_amendment='AMENDMENT.md', released_probe_reserve_cny=0,
                    hard_limit_basis='known usage + unknown reserves + in-flight reserves')


def configure(plan):
    ORIGINAL_CONFIGURE(plan)
    r.engine.BUDGET_MICROCNY = HARD_LIMIT_MICROCNY - plan['prior_exposure_microcny']


def amended_write(path, value, replace=False):
    if isinstance(value, dict) and 'budget_cny' in value:
        value = dict(value, budget_cny=HARD_LIMIT_MICROCNY / 1e6)
    r.base.raw_write(path, value, replace=replace)


def install():
    global INSTALLED
    if INSTALLED:
        return
    require_amended()
    i.load_plan = amended_load_plan
    r.Client = r.base.Client = AmendedClient
    r.configure = configure
    r.require_preregistered = r.base.require_preregistered = require_amended
    r.base.read = amended_read
    r.write = r.base.write = r.engine.write = amended_write
    INSTALLED = True


def run_test(max_questions=50):
    install()
    return r.run('test', max_questions)


def render_final_report(result, excluded):
    """Keep the original statistical renderer; update only budget/report context."""
    import vsi_v3_analysis as analysis
    original_out = analysis.OUT
    archive = OUT / 'README_PILOT_STOP.md'
    if (OUT / 'README.md').read_bytes() != archive.read_bytes():
        raise ValueError('Unexpected README before final report; do not overwrite')
    with tempfile.TemporaryDirectory(dir=i.LOCAL) as directory:
        analysis.OUT = Path(directory)
        try:
            ORIGINAL_RENDER(result, excluded)
            report = (analysis.OUT / 'README.md').read_text()
        finally:
            analysis.OUT = original_out
    report = report.replace('/¥30；', '/¥36；')
    report += ('\n预算修改见 [AMENDMENT.md](AMENDMENT.md)：试跑仅按已知usage的整轮预计花费≤¥30；'
               '已知费用、未知预留及在途预留硬上限¥36。控制台账单延迟更新，'
               '未能证实此前六次403/404请求零扣费，¥6预留仍保留。'
               '修改前未运行正式集、未查看得分；题目、条件、模型、假设和分析方法未变。\n')
    (OUT / 'README.md').write_text(report)


def analyze():
    global ORIGINAL_RENDER
    install()
    import vsi_v3_analysis as analysis
    ORIGINAL_RENDER = analysis.write_report
    analysis.write_report = render_final_report
    try:
        if not (OUT / 'scores.json').exists():
            return analysis.analyze()
        # An interruption after immutable score saves must not redo requests or
        # discard scoring records. Render the same saved result if necessary.
        result = i.read(OUT / 'scores.json')
        if (OUT / 'README.md').read_bytes() == (OUT / 'README_PILOT_STOP.md').read_bytes():
            render_final_report(result, len(i.read(OUT / 'exclusions.json')['cells']))
        return result
    finally:
        analysis.write_report = ORIGINAL_RENDER


def chunk():
    log = OUT / f'test_amended_{w.stamp()}.log'
    with log.open('xb') as stream:
        proc = subprocess.run([sys.executable, '-u', '-B', str(Path(__file__).resolve()),
                               'test', '--max-questions', '50'], cwd=ROOT,
                              stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
    r.public_export()
    w.checkpoint(f'Record VSI v3 amended-budget formal checkpoint (exit {proc.returncode})')
    w.push()
    print('Chunk test exit', proc.returncode, log.name, flush=True)
    return proc.returncode


def workflow():
    with (OUT / '.workflow.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install()
        w.tests()
        for stage in ('pilot', 'test'):
            i.load_plan(stage)
        while True:
            plan = i.load_plan('test', verify_images=False)
            counts = r.stage_counts(plan)
            if sum(counts.get(k, 0) for k in ('ok', 'transport_failure')) == len(plan['cells']):
                break
            code = chunk()
            if code:
                return code
        analyze()
        w.tests(complete=True)
        i.save(OUT / 'completion.json', dict(at=now(), all_tests_passed=True, test_counts=counts,
                                           status='scored_and_validated', budget_cny=36,
                                           amendment_sha256=i.sha(OUT / 'AMENDMENT.md')))
        w.checkpoint('Complete VSI v3 model replication under approved budget amendment')
        print('Completed', w.push(), flush=True)
        return 0


def start():
    require_amended()
    with (OUT / '.start.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pidfile = OUT / 'run.pid'
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError('Recorded PID exists; do not launch twice')
        log = OUT / f'workflow_amended_{w.stamp()}.log'
        with log.open('xb') as stream:
            proc = subprocess.Popen(['/usr/bin/nohup', '/usr/bin/caffeinate', '-dimsu',
                                     sys.executable, '-u', '-B', str(Path(__file__).resolve()), 'workflow'],
                                    cwd=ROOT, stdin=subprocess.DEVNULL, stdout=stream,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        pidfile.write_text(str(proc.pid) + '\n')
        i.save(OUT / 'events' / f'launch_amended_{w.stamp()}.json',
               dict(at=now(), pid=proc.pid, log=str(log), workers=4, budget_cny=36,
                    pilot_repeated=False, amendment_sha256=i.sha(OUT / 'AMENDMENT.md')))
        print(dict(pid=proc.pid, log=str(log)), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('freeze', 'validate', 'start', 'workflow', 'test', 'analyze'))
    p.add_argument('--max-questions', type=int, default=50)
    args = p.parse_args()
    if args.action == 'freeze':
        freeze()
    elif args.action == 'validate':
        verify()
        for stage in ('pilot', 'test'):
            print(stage, len(amended_load_plan(stage)['cells']))
    elif args.action == 'start':
        start()
    elif args.action == 'workflow':
        raise SystemExit(workflow())
    elif args.action == 'test':
        result = run_test(args.max_questions)
        raise SystemExit(2 if result.get('stop_reason') else 0)
    else:
        analyze()
