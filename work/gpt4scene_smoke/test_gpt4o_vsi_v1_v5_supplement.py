"""Synthetic paired scores and sealed observations, without reference or network access."""
from unittest.mock import patch

import pytest

import gpt4o_vsi_v1_v5_supplement as s


def fixture():
    tasks = s.science.router
    setup = [(1, tasks.DIST, 'unique', 'answered', {'R':0., 'route':1.}),
             (2, tasks.DIST, 'unique', 'refusal', {'R':0., 'route':0.}),
             (3, tasks.DIST, 'multiple', 'answered', {'R':.5, 'route':.2}),
             (4, tasks.DIST, 'multiple', 'refusal', {'R':0., 'route':0.}),
             (5, tasks.DIST, 'multiple', 'other_unparseable', {'R':0., 'route':0.}),
             (6, tasks.DIST, 'unmatched_or_rejected', 'answered', {'R':.5, 'route':.5}),
             (7, tasks.DIST, 'unique', 'transport_failure', {}),
             (8, tasks.SIZE, 'unique', 'answered', {'R':1., 'route':0.}),  # RL refusal
             (9, tasks.SIZE, 'unique', 'answered', {'R':.2}),  # RL transport failure
             (10, tasks.ROOM, 'unique', 'answered', {'R':.1, 'route':.8})]
    scored, obs = [], []
    for group in (1, 2):
        for i, task, mode, category, scores in setup:
            qid = group * 100 + i
            scene = 's0' if i < 6 else 's1'
            scores = scores.copy()
            scored.append(dict(group=group, qid=qid, question_type=task, scene_id=scene, mode=mode, scores=scores))
            row = dict(split=f'h{group}', qid=qid, scene_id=scene, question_type=task, arm='R',
                       cell_id=f'h{group}_R_{qid}', status='transport_failure' if category=='transport_failure' else 'ok',
                       refused=category=='refusal', parsed={'numeric':0 if category=='answered' else None})
            obs.append(row)
            if task == tasks.SIZE:
                obs.append(dict(row, arm='RL', cell_id=f'h{group}_RL_{qid}',refused=i==8,
                                parsed={'numeric':None}, status='ok' if i==8 else 'transport_failure'))
    return scored, obs


def test_conditional_subgroup_matches_frozen_pairs_and_bootstraps():
    scored, obs = fixture()
    result = s.supplement(scored, obs, True, 'numeric')
    groups = {r['hypothesis']:r for r in result['conditional'] if r['group']==1}
    assert set(groups)=={'H1','H2','H3','H4'}
    assert groups['H1']['planned']==10 and groups['H1']['eligible']==6
    assert groups['H1']['paired_ids']==[101,103,106,108,110]
    effect = s.science.inference([1.,.2-.5,0.,-1.,.8-.1], ['s0','s0','s1','s1','s1'], permutations=False)
    assert groups['H1']['ci95']==effect['ci95'] and groups['H1']['scene_ci95']==effect['scene_ci95']
    assert groups['H4']['difference']==-1. and groups['H4']['n']==1
    assert 'p' not in groups['H1'] and 'p_holm' not in groups['H1']
    assert len(result['distance'])==8 and [r['n'] for r in result['distance']]==[1]*8
    assert result['distance_exclusions'][0]['excluded']==dict(other_unparseable=[105],transport_failure=[107],
                                                         unmatched_or_rejected_candidate=[106])


def test_h4_not_registered_empty_strata_and_refusal_denominator(tmp_path):
    scored, obs = fixture()
    scored, obs = scored[:3], obs[:3]
    result = s.supplement(scored, obs, False, 'numeric')
    assert len(result['conditional'])==6 and all(r['hypothesis']!='H4' for r in result['conditional'])
    assert result['distance'][-1]['n']==0 and result['distance'][-1]['difference'] is None
    _, obs = fixture()
    (tmp_path/s.REVISION).mkdir()
    with patch.object(s.flow,'OUT',tmp_path):
        lines=[]
        s.append_refusal_rates(lines,'A',obs)
        s.append_refusal_rates([],'A',obs)
        rates=s.flow.read(s.REVISION+'/refusal_rates_A.json')
    first=next(r for r in rates if (r['split'],r['task'],r['arm'])==('h1',s.science.router.DIST,'R'))
    assert (first['received'],len(first['refused']),first['refusal_rate'])==(6,2,2/6)
    listed=next(r for r in rates if (r['split'],r['arm'])==('h2','RL'))
    assert listed['received']==1 and listed['refusal_rate']==1
    assert '33.33%' in '\n'.join(lines)


def test_require_score_observation_identity():
    scores, obs=fixture()
    scores[0]['scene_id']='different'
    with pytest.raises(ValueError,match='identities'):
        s.supplement(scores, obs, True, 'numeric')


def test_append_supplement_from_scored_rows_idempotent(tmp_path):
    scored, obs=fixture()
    (tmp_path/s.REVISION).mkdir()
    result=dict(protocol='numeric',by_parser={'numeric':{'per_question':scored}},
                calibration={'enable_size_list':False},prediction_sha256='fixture')
    seal=dict(stage='A',protocol='numeric',rows=obs)
    with patch.object(s.flow,'OUT',tmp_path):
        lines=[]
        s.append_supplement_a(lines,result,seal)
        s.append_supplement_a([],result,seal)
        detail=s.flow.read(s.REVISION+'/supplement_A.json')
    assert detail['prediction_sha256']=='fixture' and '未设 H4' in '\n'.join(lines)
