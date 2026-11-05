from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pytest

import sparse_v1_analysis as analysis


def synthetic_rows():
    answers = ['blue', 'chair', 'two', 'white table']
    references = [['Blue.'], ['blue chair', 'chair'], ['two', '2'], ['white wall']]
    return [dict(scene_id='scene0000_00', qid=i, answer=answer, ref_captions=refs,
                 question_type='其他', latency_seconds=.5, usage={'prompt_tokens': 100, 'completion_tokens': 2},
                 q5_matched=i != 0, mean_markers_per_frame=1.)
            for i, (answer, refs) in enumerate(zip(answers, references, strict=True))]


def test_label_swap_randomization_is_seeded_and_plus_one_corrected():
    values = np.array([.1, -.2, .4, .7])
    rng = np.random.default_rng(0)
    flips = rng.choice((-1, 1), size=(1000, len(values)))
    expected = (1 + np.count_nonzero(abs((flips * values).mean(axis=1)) >= abs(values.mean()) - 1e-12)) / 1001
    assert analysis.label_swap_p(values) == expected
    assert analysis.label_swap_p(np.zeros(12)) == 1.


def test_corpus_cider_bootstrap_and_exploratory_intersection():
    rows = synthetic_rows()
    with TemporaryDirectory() as tmp, patch.object(analysis.metrics, 'OUT', Path(tmp)):
        modules = analysis.metrics.load_official_modules(analysis.metrics.ensure_dependencies())
        old = analysis.ConditionScores(rows, modules)
        new = analysis.ConditionScores(rows[1:], modules)
        keys = tuple(new.rows)
        contributions = analysis.cider_contributions(old, keys)
        assert contributions.mean() == pytest.approx(old.point(keys)['metrics']['CIDEr'])
        with patch.object(analysis.metrics, 'resample_indices', side_effect=lambda n: np.tile(np.arange(n), (4, 1))):
            result = analysis.compare(old, new)
            matched = analysis.compare(old, new, matched_only=True)
        assert result['n'] == matched['n'] == 3
        assert result['delta'] == dict(strict_em=0., ROUGE_L=0., CIDEr=0.)
        assert result['ci95']['CIDEr'] == [0., 0.]
        assert result['p'] == dict(strict_em=1., ROUGE_L=1., CIDEr=1.)


def test_holm_uses_separate_four_test_families():
    effects = {name: dict(n=500, p=dict(strict_em=p, ROUGE_L=1., CIDEr=.001))
               for name, p in zip(analysis.HYPOTHESES, (.001, .02, .3, .7), strict=True)}
    analysis.annotate_holm(effects)
    assert [effects[name]['holm_p']['strict_em'] for name in analysis.HYPOTHESES] == pytest.approx([.004, .06, .6, .7])
    assert all(row['holm_p']['ROUGE_L'] == 1. for row in effects.values())
    assert all(row['holm_p']['CIDEr'] == pytest.approx(.004) for row in effects.values())


def test_missing_test_responses_stop_before_reference_access(tmp_path, monkeypatch):
    monkeypatch.setattr(analysis, 'OUT', tmp_path)
    cells = [dict(cell_id=f'test_{condition}_{i}', config=condition, scene_id='scene0000_00', qid=i)
             for i in range(500) for condition in ('S5_4', 'Q5_4')]
    monkeypatch.setattr(analysis.runtime, 'load_plan', lambda *args: {'cells': cells})
    with patch.object(analysis.runtime, 'read', side_effect=AssertionError('No reference or response may be read')):
        with pytest.raises(ValueError, match='not complete'):
            analysis.terminal_records({'gpt4o': tmp_path / 'g.json', 'qwen': tmp_path / 'q.json'})
