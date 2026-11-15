"""Publish the amended run using the original prediction builder, contrasts and scoring."""
import argparse
import json
from pathlib import Path

import router_v2_confirm_v1_amended as run
import router_v2_confirm_v1_analysis as analysis
import router_v2_confirm_v1_inputs as inputs


OUT = inputs.OUT
AM = run.AM


def formal_exclusions(subjects, failures):
    """Count distinct lost questions for the warning, keeping separate model denominators."""
    ids = {row['qid'] for row in subjects if row['group'] == 2 and row['task'] == inputs.REL}
    missing = {model: set() for model in inputs.MODELS}
    for failure in failures:
        if failure['group'] == 2 and failure['qid'] in ids:
            inputs.require(failure['arm'] == 'R' and failure['status'] == 'transport_failure',
                           'Unexpected formal exclusion')
            missing[failure['model']].add(failure['qid'])
    union = sorted(set().union(*missing.values()))
    return dict(eligible=len(ids), by_model={m: sorted(q) for m, q in missing.items()},
                unique_ids=union, count=len(union), opening_warning=len(union) > 6)


def validate_archive():
    for name in ('README.md', 'TESTS.json', 'RESULTS.sha256.json'):
        archive = AM / 'original_stop' / name
        inputs.git_file_matches(archive, 'HEAD')
        # The archived file and the original path at the stop commit must share the Git blob.
        inputs.require(inputs.git_blob(archive, 'HEAD') == inputs.git_blob(OUT / name, run.STOP_COMMIT),
                       'Original stop evidence differs: ' + name)


def seal():
    run.verified()
    validate_archive()
    closure = inputs.read(OUT / 'RUN_CLOSED.json')
    inputs.verify(closure['record_hashes'])
    inputs.require(sum(closure['formal_status'].values()) == 116 and closure['supplemental_cells'] == 1,
                   'Formal run is incomplete')
    analysis.seal()
    subjects = inputs.read(OUT / 'predictions.json')
    failures = inputs.read(OUT / 'exclusions.json')
    attrition = formal_exclusions(subjects, failures)
    inputs.require(attrition['eligible'] == 58 and
                   sum(map(len, attrition['by_model'].values())) == closure['formal_status'].get('transport_failure', 0),
                   'Exclusions disagree with the formal ledger')
    for model, qids in attrition['by_model'].items():
        absent = sorted(r['qid'] for r in subjects if r['group'] == 2 and r['task'] == inputs.REL
                        and 'R' not in r['models'][model]['answers'])
        inputs.require(absent == qids, 'Unmatched exclusions for ' + model)
    inputs.save(AM / 'formal_exclusions.json', attrition)
    files = [AM / 'freeze.json', AM / 'supplemental.json', AM / 'formal_exclusions.json',
             OUT / 'AMENDMENT.md', OUT / 'RUN_CLOSED.json', OUT / 'analysis_freeze.json',
             OUT / 'predictions.json', OUT / 'predictions.sha256', OUT / 'exclusions.json',
             Path(__file__).resolve(), inputs.ROOT / 'test_router_v2_confirm_v1_amended_analysis.py']
    inputs.save(AM / 'analysis_freeze.json', dict(sources={str(p): inputs.sha(p) for p in files},
                n_sealed=len(subjects), n_formal_cells=116, n_new_reference_ids=250,
                references_opened=False, scoring_functions='router_v2_confirm_v1_analysis.py (original freeze)'))


def exclusions_by_comparison(result, rows):
    """Publish the precise denominator of each contrast, including archived list conditions."""
    by_group = {}
    for g in (1, 2):
        eligible = {task: {r['qid'] for r in rows if r['group'] == g and r['task'] == task}
                    for task in inputs.TASKS}
        all_ids = set().union(*eligible.values())
        groups = {}
        for key, comparison in {**result['primary'][g], **result['secondary'][g]}.items():
            if key.startswith('d_vs_'):
                selected = all_ids
            else:
                task = inputs.REL if key in ('H1', 'a') else inputs.SIZE
                selected = eligible[task]
            paired = comparison['paired_ids']
            inputs.require(len(paired) == comparison['n'] == len(set(paired)) and set(paired) <= selected
                           and len(selected) == comparison['eligible'], 'Pair denominator differs: ' + key)
            groups[key] = dict(model=comparison['model'], method=comparison['method'],
                               comparator=comparison['comparator'], eligible=len(selected), paired=len(paired),
                               excluded_ids=sorted(selected.difference(paired)))
        by_group[g] = groups
    return by_group


def replace_stop_document(name, data):
    """Only supersede the archived stop snapshot or reproduce the exact finished report."""
    path = OUT / name
    old = (AM / 'original_stop' / name).read_bytes()
    inputs.require(path.read_bytes() in (old, data), 'Unexpected existing document: ' + name)
    if path.read_bytes() != data:
        run.atomic_bytes(path, data)


def report(result):
    scope = result['formal_exclusions']
    lines = analysis.markdown(result).splitlines()
    by_model = scope['by_model']
    missing = (f"第二批相对距离共 {scope['eligible']} 题，其中 {scope['count']} 题至少一个模型最终链路失败"
               f"（q3 有 {len(by_model['q3'])} 题，q36 有 {len(by_model['q36'])} 题）。"
               "两模型的比较各自保留有回答的题。")
    if scope['opening_warning']:
        lines[2:2] = ['**第二批相对距离的排除题数超过预定的 6 题。** ' + missing, '']
    else:
        lines.insert(lines.index('## 审计文件') - 1, missing)
    budget = result['cost']
    supplement = result['supplemental']
    supplement_status = '已收到回答' if supplement['status'] == 'ok' else '最终链路失败'
    terminal = result['formal_terminal_states']
    for index, line in enumerate(lines):
        if line.startswith('**本轮费用。**'):
            lines[index] = (f"**本轮费用。** 原试跑 10 格，另对 q3 开发题 3034 补发 1 次（{supplement_status}），"
                            f"正式 116 格。共发出 {budget['attempts']} 次 HTTP 请求，包含 "
                            f"{budget['retries']} 次格内自动重试和上述 1 次单独补发。"
                            f"有用量记录的输入 {budget['input_tokens']:,}、输出 {budget['output_tokens']:,} tokens。"
                            f"按返回用量计 ¥{budget['known_cny']:.6f}，未返回用量预留 ¥{budget['unknown_cny']:.6f}，"
                            f"累计占用 ¥{budget['exposure_cny']:.6f}，上限 ¥6。")
        elif line.startswith('新调用终态'):
            lines[index] = (f"原试跑解析或截断为 0/9，终结性链路失败 1/10，试跑整轮估价 ¥{result['pilot']['estimate_cny']:.6f}。"
                            f"正式阶段成功 {terminal.get('ok', 0)}/116 格，终结性链路失败 "
                            f"{terminal.get('transport_failure', 0)} 格。所有已收回答按官方规则评分，"
                            f"本轮与引用的历史条件合计有 {result['exclusion_count']} 条终结失败记录。")
        elif line.startswith('逐题得分见') or line.startswith('题号见 selection.json'):
            lines[index] = ("题号与冻结规则见 selection.json、freeze.json 和 AMENDMENT.md。评分前封存的预测见 "
                            "predictions.json 和 predictions.sha256。逐题得分、未舍入统计和失败记录分别见 "
                            "paired_scores.json、scores.json 和 exclusions.json。amendment/exclusions_by_comparison.json "
                            "列出各比较排除的题号。原试跑记录在 runtime/，新增尝试在 runtime_amended/，"
                            "首次停止时的报告和测试收据保存在 amendment/original_stop/。")
    return '\n'.join(lines) + '\n'


def score():
    run.verified()
    validate_archive()
    for path in (OUT / 'predictions.json', OUT / 'predictions.sha256', OUT / 'analysis_freeze.json',
                 AM / 'analysis_freeze.json', OUT / 'exclusions.json', AM / 'formal_exclusions.json'):
        inputs.git_file_matches(path, 'HEAD')
        inputs.git_file_matches(path, 'origin/main')
    inputs.verify(inputs.read(AM / 'analysis_freeze.json')['sources'])
    frozen = inputs.read(OUT / 'analysis_freeze.json')
    inputs.verify(frozen['sources'])
    inputs.require(inputs.sha(OUT / 'predictions.json') == (OUT / 'predictions.sha256').read_text().split()[0],
                   'Sealed predictions differ')
    predictions = inputs.read(OUT / 'predictions.json')
    targets = analysis.references(predictions, frozen)
    past = inputs.ROUTES['q3'] / 'per_question.json'
    inputs.git_file_matches(past, inputs.BASE_COMMIT)
    inputs.require(inputs.git_blob(past) == frozen['prior_score_blob'], 'Archived score blob differs')
    old = {r['qid']: r for r in inputs.read(past) if r['task'] in (inputs.DIST, inputs.ROOM)}
    scores = analysis.score_rows(predictions, targets, old)
    result = analysis.summarize(scores)
    closure = inputs.read(OUT / 'RUN_CLOSED.json')
    pilot = inputs.read(AM / 'pilot_gate.json')
    attrition = inputs.read(AM / 'formal_exclusions.json')
    missing = exclusions_by_comparison(result, scores)
    inputs.require(missing[2]['H1']['excluded_ids'] == attrition['by_model']['q3'] and
                   missing[2]['a']['excluded_ids'] == attrition['by_model']['q36'], 'Condition-dependent exclusion mismatch')
    cost = analysis.costs()
    inputs.require(cost['attempts'] == closure['attempts'] == 127 + cost['retries'], 'Attempt accounting mismatch')
    result.update(cost=cost, pilot=dict(pilot, projected_total_cny=pilot['estimate_cny']),
                  supplemental=inputs.read(AM / 'supplemental.json'), formal_exclusions=attrition,
                  exclusion_count=len(inputs.read(OUT / 'exclusions.json')), formal_terminal_states=closure['formal_status'],
                  new_terminal_states=closure['status'], reference_rows_read=len(targets), archived_scores_reused=len(old),
                  official_scoring_commit=analysis.official.OFFICIAL_COMMIT, bootstrap_reps=1000, permutations=10000, seed=0)
    inputs.save(OUT / 'paired_scores.json', scores)
    inputs.save(OUT / 'scores.json', result)
    inputs.save(AM / 'exclusions_by_comparison.json', missing)
    replace_stop_document('README.md', report(result).encode())


def manifest():
    """Called only after isolated repository tests have completed successfully."""
    validate_archive()
    tests = inputs.read(AM / 'TESTS.json')
    inputs.require(tests['all_passed'] and tests['module_count'] == len(list(inputs.ROOT.glob('test_*.py')))
                   and all(r['exit'] == 0 for r in tests['modules']), 'Incomplete regression suite')
    replace_stop_document('TESTS.json', (AM / 'TESTS.json').read_bytes())
    files = [p for p in sorted(OUT.rglob('*')) if p.is_file() and not p.is_relative_to(inputs.LOCAL)
             and p.name not in ('run.pid', '.gitignore') and p != OUT / 'RESULTS.sha256.json'
             and not p.name.endswith(('.lock', '.tmp'))]
    hashes = {str(p.relative_to(OUT)): inputs.sha(p) for p in files}
    data = (json.dumps(hashes, ensure_ascii=False, indent=2) + '\n').encode()
    replace_stop_document('RESULTS.sha256.json', data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('seal', 'score', 'manifest'))
    action = parser.parse_args().action
    {'seal': seal, 'score': score, 'manifest': manifest}[action]()
    print(action + ': ok')
