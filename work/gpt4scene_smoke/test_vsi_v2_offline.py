"""Offline selection/alignment checks; no API, reference values, or real video needed."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

import vsi_v2_prepare as p
import vsi_v2_frames as f


class FakeVideo:
    def __init__(self,frames):self.frames=frames;self.position=0
    def set(self,key,value):self.position=int(value);return True
    def get(self,key):return self.position
    def read(self):
        if self.position>=len(self.frames):return False,None
        item=self.frames[self.position];self.position+=1
        return True,cv2.cvtColor(item,cv2.COLOR_RGB2BGR)


class OfflineChecks(unittest.TestCase):
    def test_selection_is_deterministic_disjoint_and_caps_candidates(self):
        rows=[dict(id=n,scene_name=f'scene{n%15:04d}_00',question_type='object_counting' if n%2 else 'object_abs_distance') for n in range(780)]
        pilot,test=p.choose(rows)
        self.assertEqual((pilot,test),p.choose(rows))
        self.assertEqual(len(pilot),10);self.assertEqual(len(test),590)
        self.assertFalse({r['id'] for r in pilot}&{r['id'] for r in test})
        self.assertEqual(sum(r['question_type']=='object_counting' for r in pilot+test),300)

    def test_selection_current_manifest_has_no_prior_ids_or_references(self):
        selection=p.read(p.OUT/'selection.json')
        old,scenes=p.old_selection()
        rows=[r for part in selection['splits'].values() for r in part]
        self.assertEqual(len(rows),580);self.assertEqual(len({r['id'] for r in rows}),580)
        self.assertFalse({r['id'] for r in rows}&old)
        self.assertTrue({r['scene_id'] for r in rows}<=scenes)
        self.assertFalse(any(r['is_debiased'] for r in rows))
        self.assertFalse(any('ground_truth' in r for r in rows))

    def test_ssim_exact_identical_is_one(self):
        a=np.random.default_rng(0).integers(0,256,(240,320,3),dtype=np.uint8)
        self.assertAlmostEqual(f.masked_ssim(a,a,np.zeros(a.shape[:2],bool)),1)

    def test_masked_colour_changes_do_not_contribute(self):
        a=np.full((240,320,3),120,np.uint8);b=a.copy()
        b[80:100,80:100]=[140,0,0]
        excluded=np.zeros(a.shape[:2],np.uint8);excluded[80:100,80:100]=1
        excluded=cv2.dilate(excluded,np.ones((7,7),np.uint8)).astype(bool)
        self.assertAlmostEqual(f.masked_ssim(a,b,excluded),1)
        self.assertLess(f.masked_ssim(a,b,np.zeros(a.shape[:2],bool)),1)

    def test_rgb_ssim_detects_unmasked_disagreement(self):
        a=np.full((240,320,3),200,np.uint8);b=np.full_like(a,10)
        self.assertLess(f.masked_ssim(a,b,np.zeros(a.shape[:2],bool)),0.6)

    def test_common_height_crop_is_explicit_not_stretch(self):
        a=np.random.default_rng(1).integers(0,256,(240,320,3),dtype=np.uint8)
        self.assertAlmostEqual(f.masked_ssim(a[:239],a,np.zeros((239,320),bool)),1)

    def test_marker_detector_mask_excludes_full_red_disc(self):
        a=np.full((968,1296,3),200,np.uint8)
        cv2.circle(a,(200,300),20,(140,0,0),-1)
        mask=f.marker_exclusion(a)
        self.assertTrue(mask[int(300*320/1296),int(200*320/1296)])
        self.assertFalse(mask[0,0])

    def test_search_is_limited_to_sixty_and_prefers_exact_match(self):
        rng=np.random.default_rng(2)
        target=rng.integers(0,256,(240,320,3),dtype=np.uint8)
        frames=[np.full_like(target,30) for _ in range(200)]
        frames[73]=target;frames[150]=target
        index,score=f.best_near(FakeVideo(frames),70,len(frames),target,np.zeros(target.shape[:2],bool))
        self.assertEqual(index,73);self.assertAlmostEqual(score,1)

    def test_search_tie_prefers_closest_then_earliest(self):
        frames=[np.full((240,320,3),80,np.uint8) for _ in range(80)]
        index,score=f.best_near(FakeVideo(frames),50,80,frames[0],np.zeros((240,320),bool))
        self.assertEqual(index,50);self.assertAlmostEqual(score,1)

    def test_empty_window_is_unmatched_not_clamped_to_other_time(self):
        self.assertEqual(f.best_near(FakeVideo([]),900,200,None,None),(None,None))
        self.assertIsNone(f.video_frame(FakeVideo([]),200,200))

    def test_uniform_contains_both_endpoints(self):
        ids=np.rint(np.linspace(0,997,32)).astype(int)
        self.assertEqual(len(ids),32);self.assertEqual(ids[0],0);self.assertEqual(ids[-1],997)
        self.assertTrue(np.all(np.diff(ids)>0))

    def test_api_conversion_is_rgb_nearest512_quality95_and_no_overwrite(self):
        array=np.random.default_rng(3).integers(0,256,(480,640,3),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);row=f.prepare_api_image(array,root/'test.jpg')
            Image.fromarray(array).convert('RGB').resize((512,384),Image.Resampling.NEAREST).save(root/'expected.jpg',quality=95)
            self.assertEqual((root/'test.jpg').read_bytes(),(root/'expected.jpg').read_bytes())
            self.assertEqual(row['width'],512);self.assertEqual(row['height'],384)
            with self.assertRaises(FileExistsError):f.prepare_api_image(array,root/'test.jpg')

    def test_immutable_save_rejects_changed_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'record.json'
            p.save(path,{'n':1});p.save(path,{'n':1})
            with self.assertRaises((ValueError,FileExistsError)):p.save(path,{'n':2})


if __name__=='__main__':unittest.main()
