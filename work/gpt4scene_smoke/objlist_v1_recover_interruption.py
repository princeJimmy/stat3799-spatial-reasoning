#!/usr/bin/env python3
"""Append one authorized local-interruption resolution; never dispatch a request.

This narrow recovery tool does not establish a remote outcome or fabricate a
provider response. Frozen experiment code, prior logs and the unknown-usage
reserve remain intact. Default action is a read-only check. ``freeze`` precedes
``apply``; a second apply is safe and may finish an interrupted local write.
"""
import argparse
import collections
import json
import os
from pathlib import Path

import objlist_v1_experiment as ex

TARGET = 'dev_L1_scene0050_00_579'
ATTEMPT = 2
CELL_SHA256 = '3d0d54dcef688bbebb7f018e191d3809a0b259a9da9bf40f5f268fdfc269f346'
START_SHA256 = '53f13990e2cdc6bb4d49da10a854778574cbe9a3febb7e8fe2e4bab775a8db1d'
OLD_PIDS = (76129, 77001)
EXPECTED_COUNTS = {'ok': 83, 'transport_failure': 20, 'unknown_dispatch': 1, 'pending': 696}
EXPECTED_STARTS = 186
CODE_NAMES = ('objlist_v1_recover_interruption.py', 'test_objlist_v1_recover_interruption.py')
AUTHORIZATION = 'User approved: 按中断记录处理并继续（推荐）'


def directory():
    return ex.OUT / 'recovery_20261103'


def manifest_path():
    return directory() / 'frozen_recovery.json'


def assert_original_processes_absent():
    for pid in OLD_PIDS:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError as error:
            raise RuntimeError(f'Cannot prove original process {pid} has exited') from error
        else:
            raise RuntimeError(f'Original PID {pid} is still present; recovery refused')


def immutable(path, value):
    if path.exists():
        if ex.read(path) != value:
            raise RuntimeError(f'Existing recovery artifact differs: {path.name}')
    else:
        ex.write(path, value)


def snapshot():
    cells = ex.load_plans('dev')[0]['cells']
    target = [c for c in cells if c['cell_id'] == TARGET]
    if len(target) != 1 or target[0]['cell_sha256'] != CELL_SHA256:
        raise RuntimeError('The authorized frozen target is absent or different')
    starts = sorted((ex.OUT / 'attempt_starts').glob('*.json'))
    accounting = ex.Client('', '')
    budget = accounting.budget_snapshot()
    return dict(counts=dict(collections.Counter(ex.engine.state(c) for c in cells)),
                starts=len(starts), known_microcny=round(budget['known_settled_cny'] * 1e6),
                uncertain_microcny=round(budget['uncertain_reserve_cny'] * 1e6),
                exposure_microcny=round(budget['budget_exposure_cny'] * 1e6)), target[0]


def protected_files():
    paths = [ex.ROOT / name for name in CODE_NAMES]
    paths += [ex.plan_path('dev'), ex.plan_path('dev').with_suffix('.sha256.json'),
              ex.OUT / 'PAUSED.json', ex.OUT / 'RESUME_BLOCKED.md']
    for folder in ('attempt_starts', 'attempts', 'requests', 'responses', 'batches'):
        paths.extend(sorted((ex.OUT / folder).glob('*.json')))
    return {str(p): ex.sha(p) for p in paths}


def check_unresolved():
    ex.engine.OUT = ex.OUT
    assert_original_processes_absent()
    validation = ex.validate('dev')
    before, cell = snapshot()
    if before['counts'] != EXPECTED_COUNTS or before['starts'] != EXPECTED_STARTS:
        raise RuntimeError('Prior state differs from the approved one-cell recovery scope')
    sp, ap = ex.engine.attempt_paths(TARGET, ATTEMPT)
    if ex.sha(sp) != START_SHA256:
        raise RuntimeError('Authorized attempt start byte hash differs')
    start = ex.read(sp)
    if ap.exists() or (ex.OUT / 'responses' / f'{TARGET}.json').exists():
        raise RuntimeError('Target already has a resolution; verify the frozen recovery instead')
    if (start.get('cell_id') != TARGET or start.get('cell_sha256') != CELL_SHA256
            or start.get('attempt') != ATTEMPT
            or start.get('reserved_cost_microcny') != cell['reserved_cost_microcny']):
        raise RuntimeError('Authorized attempt start does not match the frozen cell')
    return dict(valid=True, api_called=False, target=TARGET, attempt=ATTEMPT,
                validation=validation, before=before, source_start_sha256=ex.sha(sp))


def freeze():
    ex.engine.OUT = ex.OUT
    with ex.engine.runner_lock():
        if manifest_path().exists() and manifest_path().with_suffix('.sha256.json').exists():
            return verify()
        checked = check_unresolved()
        # If a freeze was interrupted between its two immutable writes, rebuild
        # the entire manifest from current protected bytes and compare exactly.
        created_at = (ex.read(manifest_path())['created_at'] if manifest_path().exists()
                      else ex.now())
        value = dict(schema='objlist-local-interruption-v1', created_at=created_at,
                     authorization=AUTHORIZATION, target=TARGET, attempt=ATTEMPT,
                     cell_sha256=CELL_SHA256, source_start_sha256=checked['source_start_sha256'],
                     before=checked['before'], source_sha256=protected_files(),
                     policy=dict(remote_outcome='unknown', retry_allowed=False,
                         reserve='retain entire unknown-usage reserve',
                         scoring='existing transport_failure exclusion; no answer imputed',
                         completion='local bookkeeping closure only, not remote completion'))
        immutable(manifest_path(), value)
        immutable(manifest_path().with_suffix('.sha256.json'),
                  dict(sha256=ex.sha(manifest_path())))
        return dict(frozen=True, api_called=False, manifest=str(manifest_path()),
                    manifest_sha256=ex.sha(manifest_path()), before=checked['before'])


def verify():
    path = manifest_path()
    if not path.exists() or ex.sha(path) != ex.read(path.with_suffix('.sha256.json'))['sha256']:
        raise RuntimeError('Recovery manifest missing or changed')
    manifest = ex.read(path)
    if (manifest['target'] != TARGET or manifest['attempt'] != ATTEMPT
            or manifest['cell_sha256'] != CELL_SHA256 or manifest['authorization'] != AUTHORIZATION):
        raise RuntimeError('Recovery authorization or scope mismatch')
    for name, digest in manifest['source_sha256'].items():
        if ex.sha(name) != digest:
            raise RuntimeError(f'Frozen recovery source changed: {name}')
    ex.validate('dev')
    sp, _ = ex.engine.attempt_paths(TARGET, ATTEMPT)
    if ex.sha(sp) != manifest['source_start_sha256'] or ex.sha(sp) != START_SHA256:
        raise RuntimeError('Authorized start record changed')
    return manifest


def local_record(manifest):
    sp, _ = ex.engine.attempt_paths(TARGET, ATTEMPT)
    record = dict(ex.read(sp))
    record.update(status='transport_failure', http_status=None, raw_response=None,
                  response_json=None, usage=None, retry_allowed=False,
                  error_type='LocalProcessInterrupted',
                  error_message='Original local process exited before a response was saved; remote outcome is unknown.',
                  remote_outcome='unknown', provider_response_saved=False,
                  completion_semantics='local bookkeeping closure only; not a confirmed remote completion',
                  recovery_manifest=str(manifest_path()), recovery_manifest_sha256=ex.sha(manifest_path()),
                  recovery_manifest_created_at=manifest['created_at'],
                  latency_available=False,
                  latency_note='Not measured; omitted from the existing sum of recorded request latencies.')
    record.pop('latency_seconds', None)
    return record


def apply():
    ex.engine.OUT = ex.OUT
    with ex.engine.runner_lock():
        assert_original_processes_absent()
        manifest = verify()
        before, cell = snapshot()
        for key in ('starts', 'known_microcny', 'uncertain_microcny', 'exposure_microcny'):
            if before[key] != manifest['before'][key]:
                raise RuntimeError(f'Runtime state changed before recovery: {key}')
        # For tests, as well as production, derive the post-state from the frozen pre-state.
        after_counts = dict(manifest['before']['counts'])
        after_counts.pop('unknown_dispatch')
        after_counts['transport_failure'] += 1
        partial_counts = dict(after_counts)
        partial_counts['transport_failure'] -= 1
        partial_counts['pending'] += 1
        if before['counts'] not in (manifest['before']['counts'], partial_counts, after_counts):
            raise RuntimeError('Other cells changed during recovery')
        record = local_record(manifest)
        _, ap = ex.engine.attempt_paths(TARGET, ATTEMPT)
        if ap.exists() and ex.read(ap) != record:
            raise RuntimeError('Existing target attempt differs; refusing to overwrite')
        response_path = ex.OUT / 'responses' / f'{TARGET}.json'
        result = dict(cell, status='transport_failure', answer=None, reasoning_content=None,
                      usage=None, response_id=None, finish_reason=None, http_status=None,
                      original_reserve_microcny=record['original_reserve_microcny'],
                      settled_known_microcny=0,
                      uncertain_reserve_microcny=record['original_reserve_microcny'],
                      attempts=ATTEMPT, raw_response_file=str(ap),
                      error_type='LocalProcessInterrupted', remote_outcome='unknown',
                      completion_semantics=record['completion_semantics'],
                      recovery_manifest=str(manifest_path()),
                      recovery_manifest_created_at=manifest['created_at'],
                      latency_available=False)
        if response_path.exists() and ex.read(response_path) != result:
            raise RuntimeError('Existing target response differs; refusing to overwrite')
        client = ex.Client('', '')
        if not ap.exists():
            client.settle(cell, ATTEMPT, record)
        immutable(response_path, result)
        # Reconstruct even after a crash between the immutable attempt and ledger update.
        client = ex.Client('', '')
        client.save_budget()
        after, _ = snapshot()
        if after['counts'] != after_counts:
            raise RuntimeError('Unexpected post-recovery cell states')
        for key in ('starts', 'known_microcny', 'uncertain_microcny', 'exposure_microcny'):
            if after[key] != manifest['before'][key]:
                raise RuntimeError(f'Recovery changed request count or cost: {key}')
        verify()
        audit = dict(target=TARGET, attempt=ATTEMPT, authorization=AUTHORIZATION,
                     manifest_sha256=ex.sha(manifest_path()), before=manifest['before'], after=after,
                     appended_attempt_sha256=ex.sha(ap), appended_response_sha256=ex.sha(response_path),
                     api_called=False, new_attempts=0, existing_source_records_unchanged=True,
                     latency_missing_attempts=1, actual_remote_bill='unknown',
                     interpretation='One local interruption closed administratively; no provider reply invented.')
        immutable(directory() / 'applied.json', audit)
        return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', choices=('check', 'freeze', 'verify', 'apply'), default='check')
    args = parser.parse_args()
    action = check_unresolved if args.action == 'check' else globals()[args.action]
    value = action()
    if args.action == 'verify':
        value = dict(valid=True, api_called=False, manifest_sha256=ex.sha(manifest_path()))
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
