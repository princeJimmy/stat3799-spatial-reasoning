from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import routed_confirm_kimi_v1_confirmation as confirm
import routed_confirm_kimi_v1_calibration as cal

rt=confirm.rt


def row(n,arm,answer,task,status='ok'):
    return dict(qid=n,arm=arm,question_type=task,scene_id='synthetic',status=status,answer=answer)


def test_calibration_includes_invalid_sizes_and_excludes_only_transport_pairs():
    rows=[row(1,'R','8\n\nExplanation',rt.ROOM),row(2,'R','2',rt.SIZE),row(2,'RL','8',rt.SIZE),
          row(3,'R','range 1-3',rt.SIZE),row(3,'RL','4',rt.SIZE),row(4,'R','3',rt.SIZE),
          row(4,'RL',None,rt.SIZE,'transport_failure')]
    fit=cal.fit(rows,{1:4.,2:8.,3:4.,4:3.})
    assert fit['area']['coefficient']==pytest.approx(.5)
    assert fit['size']['paired_ids']==[2,3] and fit['meets_size_rule']
    assert fit['unparseable_cells']==[[3,'R']] and fit['transport_failures']==[[4,'RL']]
    original=cal.fit(rows,{1:4.,2:8.,3:4.,4:3.},original=True)
    assert original['area']['n_valid']==0 and fit['area']['n_valid']==1


def test_scope_id_filter_and_scene_identity(tmp_path):
    p=tmp_path/'fixture.parquet'
    pq.write_table(pa.table({'id':[1,2,3],'dataset':['scannet','other','scannet'],
        'scene_name':['synthetic','unused','unused'],'question_type':[rt.ROOM]*3,'ground_truth':['12','unused','unused']}),p)
    scope=[row(1,'R','12',rt.ROOM)]
    assert cal.scoped_targets(p,confirm.r.sha(p),scope)=={1:'12'}
    scope[0]['scene_id']='wrong'
    with pytest.raises(ValueError,match='identity'):cal.scoped_targets(p,confirm.r.sha(p),scope)


def test_both_sensitive_and_primary_routes_use_the_one_frozen_coefficient():
    pool=dict(unique=dict(covered=True,answer=16),candidates=[],mode='not_distance')
    primary,_=confirm.route(rt.ROOM,'8\n\nnote',None,pool,.5,True,False)
    legacy,_=confirm.route(rt.ROOM,'8\n\nnote',None,pool,.5,True,True)
    assert float(primary['route'])==8 and legacy=={'R':'','route':''}
    answers,_=confirm.route(rt.SIZE,'4','10-12',pool,.5,True,False)
    assert answers=={'R':'4.0','route':''}
    identity,_=confirm.route(rt.SIZE,'4',None,pool,.5,False,False)
    assert identity=={'R':'4.0','route':'4.0'}
    missing,_=confirm.route(rt.SIZE,'4',None,pool,.5,True,False)
    assert missing=={'R':'4.0'}


def test_calibration_must_close_before_reading_targets():
    with patch.object(cal,'analysis_guard'),patch.object(cal.r,'verify_sidecar'),patch.object(cal.r,'read',return_value={'passed':True}), \
         patch.object(cal,'closed_records',side_effect=ValueError('not sealed')),patch.object(cal,'scoped_targets') as targets:
        with pytest.raises(ValueError,match='not sealed'):cal.calibrate()
    targets.assert_not_called()


def test_formal_scoring_refuses_unpublished_predictions():
    with patch.object(cal,'analysis_guard'),patch.object(confirm.r,'verify_sidecar'), \
         patch.object(confirm.r,'committed',side_effect=ValueError('not sealed')),patch.object(cal,'scoped_targets') as targets:
        with pytest.raises(ValueError,match='not sealed'):confirm.analyze()
    targets.assert_not_called()


def test_holm_family_size_and_shared_model_rows():
    rows=[]
    for g in confirm.GROUPS:
        for task_index,task in enumerate(rt.TASKS):
            for ix in range(3):
                scores={'R':.3,'route':.3 if task==rt.SIZE else [.2,.5,.7][ix]}
                rows.append(dict(group=g,qid=100*g+task_index*3+ix,scene_id='s'+str(ix),
                                 question_type=task,mode='unique',scores=scores))
    a=confirm.summary(rows,False)
    assert set(a['primary'][1])==set(a['pooled'])=={'H1','H2','H3'}
    assert a['by_task'][1]['H1']['n']==9 and a['by_task'][1]['H4']['difference']==0
    assert 'H4' in confirm.summary(rows,True)['primary'][2]
    history=[dict(group=v['group'],qid=v['qid'],task=v['question_type'],scene=v['scene_id'],scores=v['scores']) for v in rows]
    history[0]=dict(history[0],scores={'R':.3})
    with patch.object(confirm,'historical',return_value=history):
        tab=confirm.cross_model(rows)
    assert tab[0]['n']==8 and set(tab[0]['models'])=={'Kimi','q3','q36'}


def test_formal_source_uses_original_video_bytes_and_accepts_source_aspect_ratio(tmp_path):
    from PIL import Image
    p=tmp_path/'formal.jpg'
    Image.new('RGB',(512,288)).save(p)
    path=str(p);digest=confirm.r.sha(p)
    q={'id':9,'scene_name':'test','question_type':rt.ROOM,'question':'What is the size of this room?','options':None}
    manifest={'scenes':{'test':{'R_U32':[path]*32}},'images':{path:digest}}
    c=confirm.base_cell(q,2,'R','R_U32',manifest,[],{})
    final=confirm.r.amend_cell(c,'formal',group=2)
    assert c['images']==[path]*32 and c['generation']['model']=='kimi-k2.5'
    assert final['original_prompt_sha256']==confirm.r.old.digest(rt.vsi.prompt(q))
    assert final['group']==2 and final['image_sha256']==[digest]*32
