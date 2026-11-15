"""Bind the q3 experiment to the already frozen router, subjects, list text and image bytes."""
from collections import Counter
import hashlib
import importlib.util
from pathlib import Path
import subprocess

import routed_confirm_v1_inputs as prior
import vsi_v2_inputs as vsi
from vsi_metric_confirm_v1_inputs import PRICES as HISTORICAL_PRICES

ROOT = prior.ROOT
OUT = ROOT/'results/routed_confirm_q3_v1'
LOCAL = OUT/'local_data'
OLD = prior.OUT
DEV = prior.DEV
SOURCE_COMMIT = '26ed2282049022c69116d528299a3d9c038b1996'
BUDGET = 8
GEN = dict(vsi.GEN)
PRICES = {'q3': HISTORICAL_PRICES['q3']}
COEFFICIENT_KEY = 'q3_R_G32'
ROOM_FACTOR = 0.75000000
read, save, text, sha = prior.read, prior.save, prior.text, prior.sha
verify, canonical_sha = prior.verify, prior.canonical_sha


def private_module(name):
    """Load historical code into a distinct namespace; its original callers keep their globals."""
    spec = importlib.util.spec_from_file_location('_q3_replication_'+name, ROOT/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


router = private_module('routed_confirm_v1')
router.ROOM_FACTOR = ROOM_FACTOR


def verify_registration():
    for name in ('PREREGISTRATION.md','PREREGISTRATION.sha256'):
        committed(name)
    verify({str(OUT/'PREREGISTRATION.md'): (OUT/'PREREGISTRATION.sha256').read_text().split()[0]})


def committed(name):
    for rev in ('HEAD','origin/main'):
        path = f'{rev}:./results/routed_confirm_q3_v1/{name}'
        if subprocess.check_output(['git','show',path],cwd=ROOT) != (OUT/name).read_bytes():
            raise ValueError('Published file differs: '+name)


def committed_blob(name):
    path = f'{SOURCE_COMMIT}:./results/routed_confirm_v1/{name}'
    return subprocess.check_output(['git','rev-parse',path],cwd=ROOT,text=True).strip()


def verify_blob(path, expected):
    key = subprocess.check_output(['git','hash-object',str(path)],cwd=ROOT,text=True).strip()
    if key != expected:
        raise ValueError('Historical file differs from registered commit: '+str(path))


def convert(c):
    if c['model_key'] != 'q36' or c['arm'] not in ('R','RL') or c['question_type'] != router.SIZE:
        raise ValueError('Unexpected historical cell')
    if dict(c['generation'],model=GEN['model']) != GEN:
        raise ValueError('Generation parameters differ beyond model')
    old_hash = canonical_sha({k:v for k,v in c.items() if k!='cell_sha256'})
    if old_hash != c['cell_sha256'] or len(c['images']) != 32 or len(c['image_sha256']) != 32:
        raise ValueError('Invalid historical cell or frame count')
    if hashlib.sha256(c['prompt'].encode()).hexdigest()!=c['prompt_sha256']:
        raise ValueError('Historical prompt hash mismatch')
    if router.template(c['prompt'].split('\nPlease answer')[0].split('\n\n')[-1]) != router.SIZE:
        # The public dataset uses a single sentence for the size template.
        raise ValueError('Unexpected size question template inside frozen prompt')
    upper = 250 * len(c['images']) + len(c['prompt'].encode()) + 128
    if upper > 32000:
        raise ValueError('Input reservation tier exceeded')
    pi, po = PRICES['q3']
    new = dict(c, cell_id=f'{c["phase"]}_s{c["group"]}_q3_{c["arm"]}_{c["scene_id"]}_{c["qid"]}',
               config='q3_'+c['arm'], model_key='q3', generation=dict(GEN),
               reserved_cost_microcny=upper*pi+GEN['max_tokens']*po)
    new.pop('cell_sha256')
    new['cell_sha256'] = canonical_sha(new)
    return new


def freeze():
    from vsi_v2_runtime import config
    verify_registration()
    for name in ('freeze.json','freeze.sha256'):
        verify_blob(OLD/name,committed_blob(name))
    historical = read(OLD/'freeze.json')
    verify({str(OLD/'freeze.json'):(OLD/'freeze.sha256').read_text().split()[0]})
    sources = dict(historical['sources'])
    verify(sources)
    if canonical_sha(router.metric.SYNONYMS) != historical['synonyms_sha256']:
        raise ValueError('Synonym table changed')
    if hashlib.sha256(router.objlist.HEADER_R.encode()).hexdigest() != historical['version_b_header_sha256']:
        raise ValueError('List header (b) changed')
    coefficients = DEV/'final_coefficients.json'
    native = read(coefficients)[COEFFICIENT_KEY][router.ROOM]['coefficient']
    if round(native,8)!=ROOM_FACTOR or not sources.get(str(coefficients)):
        raise ValueError('q3 B2 coefficient is inconsistent with frozen development artifact')
    for name in ('selection.json','candidates.json'):
        save(OUT/name,read(OLD/name))
        if sha(OUT/name)!=historical['sources'][str(OLD/name)]:
            raise ValueError('Subject or candidates differ from q36')
    selection = read(OUT/'selection.json')
    subjects = selection['subjects']
    if Counter(q['group'] for q in subjects) != {1:184,2:202} or len({q['id'] for q in subjects})!=386:
        raise ValueError('Unexpected holdout scope')
    index = {}
    for g,d in prior.HELD.items():
        closed = d/'RUN_CLOSED.json'
        sources[str(closed)] = sha(closed)
        ledger = read(closed)['record_hashes']
        for q in subjects:
            if q['group']!=g or (g==2 and q['task']==router.SIZE):
                continue
            p = d/'local_data/runtime/responses'/f'baseline_q3_R_{q["scene_id"]}_{q["id"]}.json'
            index[str(q['id'])] = dict(path=str(p),sha256=ledger[str(p)])
    if len(index)!=310 or set(index)!=set(read(OLD/'baseline_index.json')):
        raise ValueError('Different historical baseline subject IDs')
    verify({v['path']:v['sha256'] for v in index.values()})
    save(OUT/'baseline_index.json',index)
    endpoint, _ = config()
    for p in (*ROOT.glob('routed_confirm_q3_v1*.py'), *ROOT.glob('test_routed_confirm_q3_v1*.py'),
              OLD/'freeze.json', OLD/'freeze.sha256', OUT/'selection.json',OUT/'candidates.json',
              OUT/'baseline_index.json',OUT/'PREREGISTRATION.md',OUT/'PREREGISTRATION.sha256',OUT/'DISCLOSURE.md'):
        sources[str(p)]=sha(p)
    hashes, counts = {}, Counter()
    for phase in ('pilot','test'):
        old = prior.load_plan(phase)
        if old['endpoint']!=endpoint:
            raise ValueError('Endpoint differs from paired inputs')
        cells = [convert(c) for c in old['cells']]
        if phase=='pilot' and [c['qid'] for c in cells]!=selection['pilot_ids']:
            raise ValueError('Pilot differs from development subset')
        for c,other in zip(cells,old['cells'],strict=True):
            if any(c[k]!=other[k] for k in ('prompt','prompt_sha256','images','image_sha256')):
                raise ValueError('Paired input differs')
            counts[c['group'],c['arm']]+=1
        verify(old['images'])
        private = LOCAL/f'{phase}_request_plan.json'
        public = OUT/private.name
        save(private,dict(phase=phase,endpoint=endpoint,sources=sources,images=old['images'],cells=cells))
        save(public,dict(phase=phase,count=len(cells),private_plan_sha256=sha(private),
            q36_public_plan_sha256=historical['plan_sha256'][public.name],
            cells=[{key:c[key] for key in ('cell_id','cell_sha256','qid','scene_id','group','arm',
                        'prompt_sha256','image_sha256','generation','reserved_cost_microcny')} for c in cells]))
        hashes[public.name]=sha(public)
        save(public.with_suffix('.sha256.json'),dict(sha256=sha(public)))
    if counts!={(0,'RL'):5,(1,'RL'):69,(2,'R'):76,(2,'RL'):76}:
        raise ValueError('Unexpected new request scope')
    payload = dict(source_commit=SOURCE_COMMIT, sources=sources, method_source_sha256=historical['sources'][str(ROOT/'routed_confirm_v1.py')],
        q36_freeze_sha256=sha(OLD/'freeze.json'),synonyms_sha256=historical['synonyms_sha256'],
        version_b_header_sha256=historical['version_b_header_sha256'],room_coefficient=ROOM_FACTOR,
        room_coefficient_provenance=dict(file=str(coefficients.relative_to(ROOT)),sha256=sha(coefficients),
            key=COEFFICIENT_KEY+'.'+router.ROOM+'.coefficient',stored_value=native,decimal_places=8,development_n=570),
        plan_sha256=hashes,prices=PRICES,budget_cny=BUDGET,pilot_cells=5,formal_cells=221,reused_baselines=310,
        generation=GEN,q36_per_question_git_blob=committed_blob('per_question.json'),targets_accessed_this_run=False)
    save(OUT/'freeze.json',payload)
    text(OUT/'freeze.sha256',sha(OUT/'freeze.json')+'  freeze.json\n')


# Use the same source, plan and image verification as the original experiment.
reader = private_module('routed_confirm_v1_inputs')
reader.OUT, reader.LOCAL = OUT, LOCAL
load_plan = reader.load_plan


if __name__ == '__main__':
    freeze()
    print('Frozen cells', {p:len(load_plan(p)['cells']) for p in ('pilot','test')})
