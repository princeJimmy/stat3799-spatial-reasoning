"""Offline preparation and explicitly authorized live stages for GPT-4o VSI."""
import argparse
import fcntl
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import gpt4o_vsi_v1_inputs as inputs
import gpt4o_vsi_v1_scoring as science
import gpt4o_vsi_v1_transport as transport

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'results/gpt4o_vsi_v1'
MODEL = 'gpt-4o-2024-08-06'
SOURCE = 'dde82b060d9bf0d51797781bf889fd3ca730a5cf'
ROUTER_SHA = 'a3f9158edd6b45e4b8f7114c12119213045e4fabd0a3e4baf7787d7415d5163f'
AREA, SIZE = 'room_size_estimation', 'object_size_estimation'


def git(*args):
    return subprocess.check_output(['git', *map(str,args)], cwd=ROOT).decode().strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, content):
    """Write-once records. On resume require byte-identical data."""
    path = OUT / name
    raw = (content if isinstance(content, str) else json.dumps(content, indent=2, ensure_ascii=False)+'\n').encode()
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f'Existing frozen record differs: {name}')
    else:
        temporary = path.with_name('.'+path.name+'.'+str(os.getpid()))
        temporary.write_bytes(raw)
        try:
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return path


def read(name):
    return json.loads((OUT / name).read_bytes())


def subset(cells):
    dev = [c for c in cells if c['split']=='dev']
    calibration = [c for c in dev if (c['question_type']==SIZE and c['arm'] in ('R','RL'))
                   or (c['question_type']==AREA and c['arm']=='R')]
    by_arm = {(c['qid'],c['arm']):c for c in calibration}
    rng = random.Random(0)
    def draw(task, n):
        return rng.sample(sorted(c['qid'] for c in calibration if c['arm']=='R' and c['question_type']==task),n)
    sizes_area = draw(AREA, 2)
    sizes = draw(SIZE, 8)
    pilot = [by_arm[(qid,'R' if i<6 else 'RL')] for i,qid in enumerate(sizes_area+sizes)]
    probe = min((c for c in dev if c['question_type']=='object_counting' and c['arm']=='R'),key=lambda c:c['qid'])
    formal = [c for c in cells if c['split'] in ('h1','h2')]
    numbering = sorted((c for c in dev if c['arm'] in ('R','M')),key=lambda c:(c['qid'],c['arm']!='R'))
    if (len(cells),len(calibration),len(formal),len(numbering)) != (2078,230,830,1140):
        raise ValueError('Unexpected split/condition counts')
    return probe,pilot,calibration,formal,numbering


def freeze_method():
    upstream = ROOT/'results/routed_confirm_v1/freeze.json'
    if sha(upstream)!=ROUTER_SHA:
        raise ValueError('Router v1 upstream freeze changed')
    sources = json.loads(upstream.read_bytes())['sources']
    hashes = {}
    names = {'offline_fusion_v1.py','metric_tool_check_v2.py','metric_tool_check_v1.py','spatial_scoring.py',
             'objlist_v1.py','vsi_objlist_v1_inputs.py','vsi_v1_scoring.py','routed_confirm_v1_inputs.py',
             'routed_confirm_v1_analysis.py','routed_confirm_v1.py','vsi_v1_analysis.py',
             'vsi_metric_confirm_v2_analysis.py','final_coefficients.json'}
    for name,expected in sources.items():
        if Path(name).name not in names:
            continue
        rel = name.split('/work/gpt4scene_smoke/')[-1]
        if sha(ROOT/rel)!=expected:
            raise ValueError('Changed frozen component: '+rel)
        hashes[rel]=expected
    if {Path(p).name for p in hashes}!=names:
        raise ValueError('Incomplete router source hashes')
    save('router_freeze.json', {'source_commit':SOURCE,'upstream_sha256':ROUTER_SHA,'sources':hashes})


def price_usage(usage):
    return (usage['prompt_tokens']*2.5 + usage['completion_tokens']*10)/1_000_000


def estimate(cells):
    probe,pilot,cal,formal,num=subset(cells)
    previous=ROOT/'results/gpt4o_v1/pilot_metrics.json'
    m=json.loads(previous.read_bytes())['conditions']
    per_frame=(m['M_N_8']['mean_prompt_tokens']-m['M_N_4']['mean_prompt_tokens'])/4
    if not (math.isclose(per_frame,255) and math.isclose(
            m['U_N_8']['mean_prompt_tokens']-m['U_N_4']['mean_prompt_tokens'],4*per_frame)):
        raise ValueError('Unexpected historical image usage')
    # Independent of answers. Numeric chunks (up to 3 digits) and punctuation count
    # individually in the estimate, important for the coordinates in an object list.
    def unit(cell):
        words=re.findall(r"[A-Za-z]+|[0-9]{1,3}|[^\w\s]",cell['prompt'])
        return price_usage(dict(prompt_tokens=32*per_frame+len(words)+8,completion_tokens=2))
    paid_ids={c['cell_id'] for c in cal}
    fresh_b=[c for c in num if c['cell_id'] not in paid_ids]
    def total(rows): return sum(map(unit,rows))
    low=total([probe]+cal+[c for c in formal if c['arm']=='R'])
    high=total([probe]+cal+formal)
    lines=['# 离线用量与费用估算','',
           'ScanQA 的同题试跑中，4 帧和 8 帧平均输入为 1064.8 与 2084.8 tokens，差值折合每张图 255 tokens。本实验每格 32 张图，图像部分约 8160 tokens。输入按每百万 $2.50，含缓存命中，输出按每百万 $10。',
           '', '文本开销按英文词、至多三位的数字块和标点近似计数，另加 8 个消息 token。历史试跑输出平均约 2 tokens，此处按 2 估算。下表均用原协议。实际 tokenizer、模型输出长度、重试和未知用量会使费用变化。','',
           '| 分组 | 新请求数 | 每格平均估价（美元） | 小计（美元） |','|---|---:|---:|---:|']
    for label,rows in [('A 兼容性探测',[probe]),('A 开发 R_G32',[c for c in cal if c['arm']=='R']),
                       ('A 开发 R_G32+L',[c for c in cal if c['arm']=='RL'])]+[
                       (f"A {'第一批' if s=='h1' else '第二批'} {arm}",[c for c in formal if c['split']==s and c['arm']==arm])
                       for s in ('h1','h2') for arm in ('R','RL')]+[
                       ('B R_G32（另 122 格复用）',[c for c in fresh_b if c['arm']=='R']),
                       ('B M_N_32',[c for c in fresh_b if c['arm']=='M'])]:
        lines.append(f'| {label} | {len(rows)} | {total(rows)/len(rows):.5f} | {total(rows):.4f} |')
    lines+=['',f'A 启用尺寸清单约 ${high:.2f}，不启用约 ${low:.2f}。B 另需 ${total(fresh_b):.2f}。全程两种方案分别约 ${high+total(fresh_b):.2f} 和 ${low+total(fresh_b):.2f}。',
            f'若启用备用格式，额外 10 格试跑约 ${total(pilot):.2f}，并增加数值题提示的文本开销。试跑后按实际 usage 重新估价。',
            '',f'历史统计文件 SHA256 为 {sha(previous)}。']
    save('COST_ESTIMATE.md','\n'.join(lines)+'\n')


def compatibility(cell, row):
    usage=row.get('usage') or {}
    detail=usage.get('prompt_tokens_details') or {}
    images=detail.get('image_tokens',usage.get('image_tokens'))
    low,high=8160-32,8160+len(cell['prompt'].encode())+64
    n=usage.get('prompt_tokens')
    checks={'http_200':row.get('http_status')==200,
            'images_32':len(cell['images'])==32 and (
                (abs(images-8160)<=32) if isinstance(images,int) else isinstance(n,int) and low<=n<=high),
            'parsed': row.get('finish_reason')=='stop' and not science.refusal(row)
                      and science.parsed(row.get('answer',''),cell['question_type'],'original') is not None,
            'snapshot':row.get('model')==MODEL}
    return dict(checks=checks,passed=all(checks.values()),image_token_evidence='direct' if images is not None else 'total_prompt_proxy',
                expected_total_interval=[low,high],http_status=row.get('http_status'),usage=usage,
                returned_model=row.get('model'),cell_id=cell['cell_id'],system_fingerprint=row.get('system_fingerprint'))


def pilot_gate(cells, rows, protocol, exposure, remaining):
    prices=defaultdict(list)
    invalid=terminal=0
    for c,r in zip(cells,rows,strict=True):
        if r['status']!='ok':
            terminal+=1
        else:
            invalid+=bool(science.refusal(r) or r['finish_reason']=='length' or
                          science.parsed(r['answer'],c['question_type'],protocol) is None)
        if r.get('usage') and isinstance(r['usage'].get('completion_tokens'),int) and isinstance(r['usage'].get('prompt_tokens'),int):
            prices[c['arm']].append(price_usage(r['usage']))
    def projected(counts):
        if any(n and not prices[arm] for arm,n in counts.items()):
            return None
        return exposure+sum(n*mean(prices[arm]) for arm,n in counts.items() if n)
    full=projected(remaining)
    off=projected({**remaining,'RL':remaining['RL']-145})
    flags={'parse':invalid<=1,'transport':terminal<=2,'price':full is not None and full<=30}
    return dict(protocol=protocol,received=len(rows)-terminal,invalid_or_truncated=invalid,transport_failures=terminal,
                estimate_enabled_usd=full,estimate_disabled_usd=off,checks=flags,passed=all(flags.values()),
                use_fallback=protocol=='original' and not flags['parse'] and flags['transport'] and flags['price'])


def make_phase_one():
    freeze_method()
    cells=inputs.load_cells()
    estimate(cells)
    probe,pilot,*_=subset(cells)
    save('pilot_selection.json',{'probe':probe['cell_id'],'pricing':[c['cell_id'] for c in pilot]})
    for name in ('CALIBRATION_PLAN.md','PREREGISTRATION_DRAFT.md','NUMBERING_DRAFT.md'):
        save(str(Path(name).with_suffix('.sha256')),f'{sha(OUT/name)}  {name}\n')
    deps=['gpt4o_v1_runner.py','gpt4o_v1_inputs.py','routed_confirm_kimi_v1_calibration.py',
          'routed_confirm_kimi_v1_confirmation.py','routed_confirm_kimi_v1_revised.py']
    paths=[p for pat in ('gpt4o_vsi_v1*.py','test_gpt4o_vsi_v1*.py') for p in ROOT.glob(pat)]
    paths += [ROOT/'gpt4o_vsi_v1_test_support/sitecustomize.py']
    paths += [ROOT/name for name in deps] + [ROOT/name for name in read('router_freeze.json')['sources']]
    paths += [OUT/name for name in ('request_manifest.json','REQUEST_INPUT_AUDIT.json','COST_ESTIMATE.md',
             'router_freeze.json','CALIBRATION_PLAN.md','PREREGISTRATION_DRAFT.md','NUMBERING_DRAFT.md',
             'pilot_selection.json')]
    save('freeze.json',dict(sources={str(p.relative_to(ROOT)):sha(p) for p in sorted(set(paths))}))
    save('freeze.sha256',f"{sha(OUT/'freeze.json')}  freeze.json\n")


def check_frozen():
    for name,digest in read('freeze.json')['sources'].items():
        if sha(ROOT/name)!=digest:
            raise ValueError('Phase-one SHA mismatch: '+name)
    for p in (OUT/'freeze.json', OUT/'freeze.sha256'):
        if git('rev-parse','origin/main:./'+str(p.relative_to(ROOT)))!=git('hash-object',p):
            raise ValueError('Phase-one freeze must be on main before dispatch')


def publish(message):
    if git('branch','--show-current') != 'main' or git('remote','get-url','origin').removesuffix('.git') not in (
        'https://github.com/princeJimmy/stat3799-spatial-reasoning','git@github.com:princeJimmy/stat3799-spatial-reasoning'):
        raise RuntimeError('Unexpected publication branch or remote')
    # A single literal pathspec, ignored raw data / PID / logs never included.
    scope=str(OUT.relative_to(ROOT))
    bad=re.compile(rb'(?:sk-(?:proj-|ws-)?[A-Za-z0-9._-]{25,}|Bearer\s+[A-Za-z0-9._-]{22,}|data:image/[^;]+;base64,[A-Za-z0-9+/]{80})')
    names=subprocess.check_output(['git','ls-files','--modified','--others','--exclude-standard','-z','--',scope],cwd=ROOT)
    for name in filter(None,names.decode().split('\0')):
        path=ROOT/name
        if path.suffix not in ('.md','.sha256','.json') or path.is_symlink() or not path.is_file() or bad.search(path.read_bytes()):
            raise ValueError('Unexpected result file for publication: '+name)
    if names:
        git('add','--',scope)
        git('diff','--cached','--check','--',scope)
        git('commit','--only','-m',message,'--',scope)
    git('push','origin','main')
    return git('rev-parse','HEAD')


def verify_published_if_present(path):
    relative='./'+str(path.relative_to(ROOT))
    exists=subprocess.run(['git','cat-file','-e','origin/main:'+relative],cwd=ROOT,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if exists.returncode==0 and git('hash-object',path)!=git('rev-parse','origin/main:'+relative):
        raise ValueError('Previously published artifact changed: '+path.name)


def restore_report(part):
    source=OUT/f'REPORT_{part}.md'
    verify_published_if_present(source)
    science.write(OUT/'README.md',source.read_text(),mutable=True)


def test_and_publish(message):
    subprocess.run([sys.executable,'-B',str(ROOT/'gpt4o_vsi_v1_tests.py')],cwd=ROOT,check=True)
    return publish(message)


def summary():
    attempts=[json.loads(p.read_bytes()) for p in (OUT/'runtime/attempts').glob('*.json')]
    def dist(key):
        return dict(Counter(str(r.get(key) or '(missing)') for r in attempts if r.get('http_status')==200))
    return dict(models=dist('model'),fingerprints=dist('system_fingerprint'),attempts=len(attempts),
                retries=sum(r['attempt']>1 for r in attempts),parts=transport.ledger_snapshot()['parts'])


def diagnostics(cells, rows, protocol):
    obs=science.observations(cells,{r['cell_id']:r for r in rows},protocol)
    return dict(received=sum(v['status']=='ok' for v in obs),
                invalid=sum(v['status']=='ok' and v['parsed'][protocol] is None for v in obs),
                truncated=sum(v['truncated'] for v in obs),refused=sum(v['refused'] for v in obs),
                transport_failures=sum(v['status']!='ok' for v in obs))


def execute(stage):
    check_frozen()
    cells=inputs.load_cells()
    probe,pilot,cal,formal,num=subset(cells)
    if {'probe':probe['cell_id'],'pricing':[c['cell_id'] for c in pilot]}!=read('pilot_selection.json'):
        raise ValueError('Frozen pricing selection differs')

    def run(rows,part,protocol,namespace='main'):
        return transport.run_cells(rows,part,protocol,namespace=namespace,
                on_checkpoint=lambda:publish(f'Checkpoint GPT-4o VSI {part} responses'))

    def stop(message):
        save('STOP_'+stage+'.md','# 阶段停止\n\n'+message+'\n')
        publish('Preserve GPT-4o VSI stop and attempt records')
        print(message,flush=True)

    def seal(label,rows,reply,protocol,calibration=None):
        science.seal(label,rows,{r['cell_id']:r for r in reply},protocol,calibration)
        publish('Seal GPT-4o VSI '+label+' predictions before scoring')

    def protocol_receipt(protocol,rows,part):
        return [transport.get_response(c['cell_id'],protocol,namespace=part) for c in rows]

    def report_state(protocol):
        report=summary()
        observations={'兼容性探测':diagnostics([probe],protocol_receipt('original',[probe],'probe'),'original')}
        if protocol=='numeric':
            observations['原协议退役试跑']=diagnostics(pilot,protocol_receipt('original',pilot,'main'),'original')
        report['stage_diagnostics']=observations
        return report

    for artifact in ('MODEL_CHECK.json','PILOT_original.json','PILOT_numeric.json','PREREGISTRATION.md',
                     'PREREGISTRATION.sha256','PREREGISTRATION_B.md','PREREGISTRATION_B.sha256'):
        if (OUT/artifact).exists():
            verify_published_if_present(OUT/artifact)
    if stage=='A' and (OUT/'REPORT_B.md').exists():
        print('Both A and B reports already exist. Use the B entry point to verify final publication.')
        return
    if stage=='A' and not (OUT/'REPORT_A.md').exists():
        if not (OUT/'MODEL_CHECK.json').exists():
            row=run([probe],'A','original','probe')[0]
            save('MODEL_CHECK.json',compatibility(probe,row))
            publish('Record GPT-4o VSI model compatibility')
        if not read('MODEL_CHECK.json')['passed']:
            return stop('兼容性探测未通过，见 MODEL_CHECK.json。')
        for protocol in ('original','numeric'):
            filename=f'PILOT_{protocol}.json'
            if not (OUT/filename).exists():
                replies=run(pilot,'A',protocol)
                completed={c['cell_id'] for c in pilot}
                pending=Counter(c['arm'] for c in cal+formal if c['cell_id'] not in completed)
                receipt=pilot_gate(pilot,replies,protocol,transport.ledger_snapshot()['parts']['A']['exposure_usd'],pending)
                save(filename,receipt)
                publish('Record GPT-4o '+protocol+' pricing and format gate')
            receipt=read(filename)
            if receipt['passed']:
                break
            if not receipt['use_fallback']:
                return stop('试跑触发停止门槛，见 '+filename+'。')
        replies=run(cal,'A',protocol)
        seal('calibration',cal,replies,protocol)
        calibration=science.score_calibration()
        publish('Freeze GPT-4o development calibration')
        prereg=(OUT/'PREREGISTRATION_DRAFT.md').read_text().replace('确证预注册草稿','确证预注册',1)
        prereg += (f"\n## 开发校准冻结值\n\n协议为 {protocol}，面积系数 {calibration['coefficient']!r}，"
                   f"尺寸附清单{'启用，批内 Holm 检验四项' if calibration['enable_size_list'] else '停用，批内 Holm 检验三项'}。"
                   f"参数见 calibration_values.json（SHA256 {sha(OUT/'calibration_values.json')}）。\n")
        doc=save('PREREGISTRATION.md',prereg)
        save('PREREGISTRATION.sha256',sha(doc)+'  PREREGISTRATION.md\n')
        publish('Preregister GPT-4o holdout tests after calibration')
        selected=[c for c in formal if c['arm']=='R' or calibration['enable_size_list']]
        seal('A',selected,run(selected,'A',protocol),protocol,calibration)
        science.score_a()
        science.render_report(('A',),report_state(protocol))

    if stage=='A':
        if not (OUT/'REPORT_A.md').is_file():
            raise RuntimeError('A report missing')
        restore_report('A')
        revision=test_and_publish('Report GPT-4o router confirmation and VSI 483-question baseline')
        print('A published', revision,flush=True)
        return

    # This guard requires the independently committed A report before the B registration.
    report=OUT/'REPORT_A.md'
    if not report.is_file() or git('hash-object',report)!=git('rev-parse','origin/main:./'+str(report.relative_to(ROOT))):
        raise RuntimeError('Publish A report before B')
    protocol=read('calibration_values.json')['protocol']
    if not (OUT/'PREREGISTRATION_B.md').exists():
        ledger=transport.ledger_snapshot()
        remaining=min(26-ledger['parts']['B']['exposure_usd'],58-ledger['total']['exposure_usd'])
        if remaining<22:
            note=report_state(protocol)
            note['B_skip_reason']=f'启动前可用预算 \u0024{remaining:.4f}，低于 \u002422'
            save('B_SKIPPED.md',note['B_skip_reason']+'\n')
            (OUT/'README.md').write_bytes(report.read_bytes()+('\n'+note['B_skip_reason']+'。\n').encode())
            publish('Document GPT-4o numbering budget gate')
            return
        doc=save('PREREGISTRATION_B.md',(OUT/'NUMBERING_DRAFT.md').read_text()
             +f"\n采用协议 {protocol}。A 报告提交 {git('log','-1','--format=%H','--',report)}，可用预算 \u0024{remaining:.4f}。\n")
    doc=OUT/'PREREGISTRATION_B.md'
    save('PREREGISTRATION_B.sha256',sha(doc)+'  PREREGISTRATION_B.md\n')
    publish('Preregister GPT-4o VSI numbering comparison')
    if not (OUT/'REPORT_B.md').exists():
        seal('B',num,run(num,'B',protocol),protocol)
        science.score_b()
        science.render_report(('A','B'),report_state(protocol))
    restore_report('B')
    print('B published',test_and_publish('Report GPT-4o VSI cross-frame numbering comparison'),flush=True)


def start(stage):
    from datetime import datetime
    local=OUT/'local_data'
    local.mkdir(exist_ok=True)
    log=local/(f'{stage}_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.log')
    with log.open('xb') as stream:
        proc=subprocess.Popen(['nohup','caffeinate','-dimsu',sys.executable,'-B','-u',str(Path(__file__).resolve()),
                               'run','--stage',stage,'--key-ready'],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL,start_new_session=True)
    (OUT/'run.pid').write_text(str(proc.pid)+'\n')
    print(proc.pid,log)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','run','launch'))
    parser.add_argument('--stage',choices=('A','B'),default='A')
    parser.add_argument('--key-ready',action='store_true',help='Set only after the user has confirmed the experiment key is ready.')
    args=parser.parse_args()
    if args.action=='prepare':
        return make_phase_one()
    if not args.key_ready:
        parser.error('Stage two requires explicit key-ready notification.')
    if args.action=='launch':
        return start(args.stage)
    local=OUT/'local_data'; local.mkdir(exist_ok=True)
    with (local/'workflow.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            execute(args.stage)
        except (transport.BudgetStop,transport.InterruptedRun,transport.RateLimitStop):
            publish('Checkpoint stopped GPT-4o VSI run')
            raise


if __name__=='__main__':
    main()
