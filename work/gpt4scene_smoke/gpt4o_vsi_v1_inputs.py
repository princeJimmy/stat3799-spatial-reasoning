"""Freeze answer-free GPT-4o inputs and verify them against historical Qwen HTTP receipts."""
import argparse
import base64
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from vsi_v1_scoring import is_mc

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_vsi_v1'
MANIFEST = OUT / 'request_manifest.json'
AUDIT = OUT / 'REQUEST_INPUT_AUDIT.json'
PROMPTS = OUT / 'local_data/request_prompts.json'
GENERATION = dict(model='gpt-4o-2024-08-06', temperature=0, top_p=1, max_tokens=256, seed=0)
SUFFIX = 'Answer with a single number only. Do not include units, ranges, or any explanation.'
PROTOCOLS = ('original', 'numeric')
EXPECTED = {'dev_R': 570, 'dev_M': 570, 'dev_RL': 108, 'h1_R': 483, 'h1_RL': 69, 'h2_R': 202, 'h2_RL': 76}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')


def read(path):
    return json.loads(path.read_bytes())


def put(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f'Existing frozen file differs: {path.name}')
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(raw)


def stamp(path):
    put(path.with_suffix('.sha256'), (digest(path.read_bytes()) + '  ' + path.name + '\n').encode())


def source_cells(study, stage):
    folder = ROOT/'results'/study
    public_path = folder/(stage + '_request_plan.json')
    public_raw = public_path.read_bytes()
    if digest(public_raw) != read(public_path.with_suffix('.sha256.json'))['sha256']:
        raise ValueError(f'Historical public plan changed: {study}')
    public = json.loads(public_raw)
    private_path = ROOT / relative_image(public.get('private_plan', folder/'local_data'/public_path.name))
    private_raw = private_path.read_bytes()
    if digest(private_raw) != public['private_plan_sha256']:
        raise ValueError(f'Historical answer-free prompt plan changed: {study}')
    private = json.loads(private_raw)
    if len(private['cells']) != len(public['cells']):
        raise ValueError(f'Historical plan count mismatch: {study}')
    index_path = folder/'runtime/request_index.json'
    receipts = {row['cell_id']:row for row in read(index_path)}
    sources = {'public_plan': str(public_path.relative_to(ROOT)), 'public_sha256': digest(public_raw),
               'private_plan_sha256': public['private_plan_sha256'], 'request_index_sha256': digest(index_path.read_bytes())}
    return private['cells'], receipts, sources


def select_arm(study, cell):
    cfg = cell['config']
    if study in ('vsi_v2', 'vsi_v3'):
        return {'M_N_32': ('dev','M'), 'R_G32': ('dev','R')}.get(cfg)
    if study == 'vsi_objlist_v1':
        if cfg in ('q36_RL','q3_RL') and cell['question_type']=='object_size_estimation':
            return 'dev','RL'
    elif study in ('vsi_metric_confirm_v1','vsi_metric_confirm_v2'):
        if cfg in ('q36_R','q3_R'):
            return ('h1' if study.endswith('v1') else 'h2'),'R'
    elif study == 'routed_confirm_v1':
        return 'h'+str(cell['group']), cell['arm']
    return None


def prompt_for(cell, protocol):
    if protocol not in PROTOCOLS:
        raise ValueError(f'Unsupported protocol {protocol}')
    text = cell['prompt']
    if digest(text.encode()) != cell['prompt_sha256']:
        raise ValueError(f"Frozen prompt changed: {cell['cell_id']}")
    if protocol == 'numeric' and not is_mc(cell['question_type']):
        return text+'\n'+SUFFIX
    return text


def relative_image(path):
    path = Path(path)
    if not path.is_absolute():
        return str(path)
    if path.is_relative_to(ROOT):
        return str(path.relative_to(ROOT))
    # Published plans from the original checkout store absolute paths.
    # Rebase only the known data subtree on machines with a different checkout.
    for index in range(len(path.parts)-2):
        if path.parts[index:index+3] == ('work','gpt4scene_smoke','results'):
            return str(Path(*path.parts[index+2:]))
    raise ValueError(f'Unknown historical data path: {path}')


def jpeg_block(paths, hashes):
    """Images-first array fragments. Split only at JSON token boundaries."""
    if len(paths) != 32 or len(hashes) != 32:
        raise ValueError('Expected exactly 32 ordered frames and 32 SHA256 digests')
    qwen, openai = [], []
    for path, expected in zip(paths,hashes,strict=True):
        raw = (ROOT/path).read_bytes()
        if digest(raw) != expected:
            raise ValueError(f'Frozen image changed: {path}')
        if not raw.startswith(b'\xff\xd8\xff'):
            raise ValueError(f'Expected JPEG: {path}')
        url = 'data:image/jpeg;base64,' + base64.b64encode(raw).decode('ascii')
        part = dict(type='image_url',image_url=dict(url=url))
        qwen.append(encode(part))
        part['image_url']['detail']='high'
        openai.append(encode(part))
    return b', '.join(qwen), b', '.join(openai)


def assemble(generation, images_block, prompt):
    # Identical to the historical json.dumps(..., ensure_ascii=False) wire layout.
    return b''.join([encode(generation)[:-1], b', "messages": [{"role": "user", "content": [',
                     images_block,b', ',encode(dict(type='text',text=prompt)),b']}]}' ])


def body_bytes(cell, protocol):
    """Return the exact authenticated bytes to transmit, rechecking each file on disk."""
    text = prompt_for(cell,protocol)
    _, frames = jpeg_block(cell['images'],cell['image_sha256'])
    raw = assemble(GENERATION,frames,text)
    if digest(raw) != cell['body_sha256'][protocol]:
        raise ValueError(f"Frozen body changed: {cell['cell_id']} ({protocol})")
    return raw


def source_rows():
    history = [('vsi_v2','test'),('vsi_v3','test'),('vsi_objlist_v1','stage1'),
               ('vsi_metric_confirm_v1','baseline'),('vsi_metric_confirm_v2','baseline'),
               ('routed_confirm_v1','test')]
    cases, prompts, sources = {}, {}, {}
    historical_checks = Counter()
    # Reuse verified image blocks only in this read-only offline compilation.
    cached = lru_cache(maxsize=8)(jpeg_block)
    for study,stage in history:
        cells,receipts,sources[study] = source_cells(study,stage)
        for old in cells:
            arm = select_arm(study,old)
            if not arm:
                continue
            split, arm = arm
            name = f"{split}_{arm}_{old['qid']}"
            row = dict(cell_id=name,split=split,qid=int(old['qid']),scene_id=old['scene_id'],
                       question_type=old['question_type'],arm=arm,images=[relative_image(p) for p in old['images']],
                       image_sha256=old['image_sha256'],prompt_sha256=old['prompt_sha256'])
            if 'ground_truth' in old or digest(old['prompt'].encode()) != row['prompt_sha256']:
                raise ValueError(f'Unexpected historical prompt schema: {name}')
            qwen, gpt = cached(tuple(row['images']),tuple(row['image_sha256']))
            receipt = receipts[old['cell_id']]
            historical = assemble(old['generation'],qwen,old['prompt'])
            if (digest(historical) != receipt['request_body_sha256'] or len(historical)!=receipt['request_bytes']
                    or old['cell_sha256']!=receipt['cell_sha256'] or receipt['content_order']!='images then text'):
                raise ValueError(f"Historical HTTP receipt mismatch: {study} {old['cell_id']}")
            provenance = {'study':study,'cell_id':old['cell_id'],'wire_sha256':receipt['request_body_sha256']}
            historical_checks[study]+=1
            if name in cases:
                if any(cases[name][k]!=v for k,v in row.items()):
                    raise ValueError(f'Historical model inputs do not agree: {name}')
                cases[name]['sources'].append(provenance)
                continue
            text = old['prompt']
            new_body = assemble(GENERATION,gpt,text)
            alternate = prompt_for(dict(row,prompt=text),'numeric')
            row['body_sha256'] = {'original':digest(new_body),'numeric':digest(assemble(GENERATION,gpt,alternate))}
            row['numeric_prompt_sha256'] = digest(alternate.encode())
            row['sources'] = [provenance]
            cases[name] = row
            prompts[row['prompt_sha256']] = text
    cached.cache_clear()
    counts = Counter(r['split']+'_'+r['arm'] for r in cases.values())
    if counts != EXPECTED:
        raise ValueError(f'Unexpected cell counts: {counts}')
    splits = {s:{r['qid'] for r in cases.values() if r['split']==s} for s in ('dev','h1','h2')}
    if len(set.union(*splits.values())) != sum(map(len,splits.values())):
        raise ValueError('Unexpected overlap between question splits')
    return list(cases.values()),prompts,sources,dict(historical_checks)


def manifest_rows():
    expected=MANIFEST.with_suffix('.sha256').read_text().split()[0]
    raw=MANIFEST.read_bytes()
    if digest(raw)!=expected:
        raise ValueError('Frozen request manifest changed')
    return json.loads(raw)


def load_cells():
    """Load prompts from the local answer-free cache; public manifests contain hashes."""
    manifest=manifest_rows()
    prompts_raw=PROMPTS.read_bytes()
    if digest(prompts_raw)!=manifest['prompts_file_sha256']:
        raise ValueError('Local prompt file changed')
    prompts=json.loads(prompts_raw)
    return [dict(row,prompt=prompts[row['prompt_sha256']]) for row in manifest['cells']]


def dry_run(cells):
    # Again read the frozen JPEGs; cache frame fragments only within this verification.
    cached=lru_cache(maxsize=8)(jpeg_block)
    count=0
    for cell in cells:
        _, frames=cached(tuple(cell['images']),tuple(cell['image_sha256']))
        for protocol in PROTOCOLS:
            text=prompt_for(cell,protocol)
            if digest(assemble(GENERATION,frames,text))!=cell['body_sha256'][protocol]:
                raise ValueError(f"Offline body audit failed: {cell['cell_id']} {protocol}")
            count+=1
    return count


def prepare():
    cells,prompts,sources,historical_checks=source_rows()
    prompts_raw=encode(prompts)+b'\n'
    put(PROMPTS,prompts_raw)
    manifest={'schema':1,'path_base':'work/gpt4scene_smoke','model':GENERATION['model'],
              'protocols':list(PROTOCOLS),'prompts_file_sha256':digest(prompts_raw),'conditions':EXPECTED,'cells':cells}
    put(MANIFEST,encode(manifest)+b'\n');stamp(MANIFEST)
    count=dry_run(load_cells())
    audit={'scope':'offline; pre-existing answer-free request manifests and HTTP digests only',
           'requests_sent':0,'reference_answers_read':0,'model':GENERATION['model'],'generation':GENERATION,
           'conditions':EXPECTED,'cell_count':len(cells),'wire_bodies_dry_run':count,
           'unique_files':len({p for r in cells for p in r['images']}),'image_placements':32*len(cells),
           'historical_wire_body_checks':historical_checks,'sources':sources,
           'manifest_sha256':digest(MANIFEST.read_bytes()),'original_content_matches':True,
           'order':'32 individually hash-verified JPEGs followed by original UTF-8 prompt',
           'field_differences':['model','add seed=0','omit enable_thinking','image_url.detail=high'],
           'numeric_fallback':'numeric tasks append one newline and the frozen numeric-only instruction; MC unchanged',
           'applicable_numeric_fallback_cells':sum(r['numeric_prompt_sha256']!=r['prompt_sha256'] for r in cells)}
    put(AUDIT,(json.dumps(audit,ensure_ascii=False,indent=2)+'\n').encode());stamp(AUDIT)
    return audit


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','dry-run'])
    if p.parse_args().action=='prepare':
        a=prepare();print('Frozen',a['cell_count'],'cells;',a['wire_bodies_dry_run'],'body hashes verified')
    else:
        print('Verified offline bodies:',dry_run(load_cells()))
