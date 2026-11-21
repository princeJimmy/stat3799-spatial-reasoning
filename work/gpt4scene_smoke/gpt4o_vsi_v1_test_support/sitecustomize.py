"""Run regression fixtures without contacting services or changing real experiment files."""
import os
import sys

ROOT = os.path.realpath(os.getcwd())
RESULTS = ROOT + '/results/'
PROTECTED = ('vsi_v1', 'vsi_v2', 'vsi_v3', 'vsi_metric_confirm_v1', 'vsi_metric_confirm_v2',
             'routed_confirm_v1', 'routed_confirm_q3_v1', 'router_v2_confirm_v1')


def local_path(path):
    if not isinstance(path, (str, bytes, os.PathLike)):
        return ''
    return os.path.abspath(os.fsdecode(path))


def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise PermissionError('Online calls disabled in regression tests')
    if event == 'open':
        path = local_path(args[0])
        if os.path.basename(path).startswith('.env') and path.startswith(ROOT + '/'):
            raise PermissionError('Experiment keys are unavailable in offline tests')
        if path.startswith(ROOT + '/') and path.endswith('.parquet'):
            raise PermissionError('Real annotations are unavailable in offline tests')
        if not path.startswith(ROOT + '/'):
            return
        mode = args[2] if len(args)>2 and isinstance(args[2],int) else 0
        if mode & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError('Real project files are read-only in regression tests')
        base = os.path.basename(path)
        holdout = {'vsi_v1','vsi_metric_confirm_v1','vsi_metric_confirm_v2','routed_confirm_v1',
                   'routed_confirm_q3_v1','router_v2_confirm_v1'}
        # The split-overlap test only needs IDs and scene names. The public v1
        # selection contains task labels and hashes, with no questions, answers or scores.
        metadata_only = path == RESULTS + 'vsi_v1/selection.json'
        if path.startswith(RESULTS) and path[len(RESULTS):].split('/',1)[0] in holdout and not metadata_only:
            if base.endswith(('.parquet','.jsonl')) or base in {
                    'selection.json','questions.json','predictions.json','tool_answers.json','scores.json',
                    'paired_scores.json','per_question.json','references.json','request_plan.json',
                    'test_request_plan.json','README.md','SELECTION.md'} or any(
                    part in path.split('/') for part in ('attempt_starts','attempts','responses','requests')):
                raise PermissionError('Real held-out questions and results are disabled in regression tests')
        if path.startswith(RESULTS) and path[len(RESULTS):].split('/', 1)[0] in PROTECTED:
            if path.endswith('.parquet') or base in ('scores.json','paired_scores.json','per_question.json','references.json'):
                raise PermissionError('Real annotations and held-out scores are disabled in regression tests')
    if event in ('os.remove', 'os.rmdir', 'os.mkdir', 'os.rename', 'os.chmod', 'os.link', 'os.symlink'):
        paths = args[:2] if event in ('os.rename', 'os.link','os.symlink') else args[:1]
        for raw in paths:
            if local_path(raw).startswith(ROOT + '/'):
                raise PermissionError('Real project files are read-only in regression tests')


sys.addaudithook(guard)
sys.gpt4o_vsi_test_guards = True
