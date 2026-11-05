import json

import numpy as np
import pytest

import gpt4o_v1_analysis as analysis


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')


def test_gate_requires_complete_settled_core(monkeypatch, tmp_path):
    monkeypatch.setattr(analysis, 'QUESTIONS', 2)
    stages = {}
    for stage in ('4', '8'):
        cells = []
        for markers in ('M', 'U'):
            config = f'{markers}_N_{stage}'
            for qid in range(2):
                cell_id = f'{stage}_{config}_{qid}'
                cell = dict(cell_id=cell_id, config=config, qid=qid, stage=stage,
                            scene_id='fake', cell_sha256=cell_id)
                cells.append(cell)
                write(tmp_path / 'responses' / f'{cell_id}.json', dict(cell, status='ok',
                      model=analysis.MODEL, answer='chair'))
        stages[stage] = {'cells': cells}
    write(tmp_path / 'checkpoint_bev.json', {'skipped': True})
    orphan = tmp_path / 'attempt_starts/a.json'
    write(orphan, {'attempt': 1})
    with pytest.raises(ValueError, match='unresolved'):
        analysis.terminal_records(stages.__getitem__, tmp_path)
    write(tmp_path / 'attempts/a.json', {'attempt': 1})
    records, identities, optional = analysis.terminal_records(stages.__getitem__, tmp_path)
    assert len(records) == 8 and len(identities) == 2 and optional['skipped']
    (tmp_path / 'responses/8_M_N_8_0.json').unlink()
    with pytest.raises(ValueError, match='not complete'):
        analysis.terminal_records(stages.__getitem__, tmp_path)


def test_official_scoring_paired_difference_and_resampling(tmp_path):
    old = []
    new = []
    for i, (a, b) in enumerate([('red', 'blue'), ('blue', 'blue'), ('red', 'blue'), ('red', 'red')]):
        row = dict(scene_id='fake', qid=i, obj_id=1, ref_captions=['blue', 'sky blue'],
                   usage={'prompt_tokens': 1024, 'completion_tokens': 2})
        old.append(dict(row, answer=a))
        new.append(dict(row, answer=b))
    # A question without a successful counterpart cannot enter the denominator.
    old.append(dict(old[0], qid=9))
    with analysis.official_scorer(tmp_path) as scorer:
        old, new = (analysis.metrics.score_binary(rows, scorer.clean_answer, scorer.answer_match)
                    for rows in (old, new))
        pair = analysis.estimate_pair(old, new, scorer)
    assert pair['n'] == 4
    assert pair['delta']['strict_em'] == pytest.approx(.5)
    assert pair['mcnemar']['mcnemar_exact_two_sided_p'] == .5
    assert pair['bootstrap'] == {'resamples': 1000, 'seed': 0}
    assert pair['strict_em_ci95'][0] <= .5 <= pair['strict_em_ci95'][1]
    assert {'ROUGE_L', 'CIDEr', 'Bleu_4', 'METEOR', 'EM1', 'EM1_corrected'} <= pair['delta'].keys()


def test_gee_reports_four_frame_model_marker_term():
    rng = np.random.default_rng(37)
    rows = {model: {} for model in ('qwen', 'gpt4o')}
    rates = {'qwen': {'M_N_4': .50, 'U_N_4': .40, 'M_N_8': .57, 'U_N_8': .53},
             'gpt4o': {'M_N_4': .70, 'U_N_4': .43, 'M_N_8': .70, 'U_N_8': .57}}
    for model, configs in rates.items():
        for condition, rate in configs.items():
            rows[model][condition] = [dict(scene_id=f'fake{i // 6}', qid=i, strict_em=int(x))
                                      for i, x in enumerate(rng.binomial(1, rate, size=120))]
    # A missing Qwen prediction excludes that question from all eight GEE arms.
    rows['qwen']['M_N_8'].pop()
    result = analysis.estimate_gee(rows)
    assert result['status'] == 'ok'
    assert result['reference']['frames'] == 4
    assert result['n_questions'] == 119 and result['n_rows'] == 8 * 119

    def odds(model, condition):
        p = np.mean([r['strict_em'] for r in rows[model][condition][:119]])
        return p / (1 - p)

    for frame, term in ((4, 'model_x_markers'), (8, 'model_x_markers_at_8')):
        expected = (odds('gpt4o', f'M_N_{frame}') / odds('gpt4o', f'U_N_{frame}')) / (
                    odds('qwen', f'M_N_{frame}') / odds('qwen', f'U_N_{frame}'))
        assert result[term]['odds_ratio'] == pytest.approx(expected, rel=1e-6)
        assert 0 <= result[term]['p'] <= 1


def test_cost_includes_usage_from_failed_retries_and_pilot(tmp_path):
    write(tmp_path / 'budget_ledger.json', dict(spent_usd=.01004, uncertain_reserve_usd=0,
          input_usd_per_million=2.5, output_usd_per_million=10))
    for i, stage in enumerate(('pilot', '4')):
        write(tmp_path / f'attempts/{i}.json', dict(stage=stage, config='M_N_4',
              status='transport_failure' if i else 'ok', model=analysis.MODEL,
              system_fingerprint=f'fp_{i}', usage={'prompt_tokens': 2000, 'completion_tokens': 2}))
    costs = analysis.cost_and_models(tmp_path)
    assert costs['total_usage_cost_usd'] == pytest.approx(.01004)
    assert costs['cost_by_stage_condition']['4/M_N_4'] == pytest.approx(.00502)
    assert costs['fingerprint_changed'] is True
