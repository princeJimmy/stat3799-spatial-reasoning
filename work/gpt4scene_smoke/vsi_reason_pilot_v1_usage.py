"""AMENDMENT: derive token splits from total completion minus reasoning.

Never changes a request, raw attempt/response, score, contrast, CI, or gate.
Run snapshot during inference; run finalize only after the background job exits.
"""
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys

import vsi_reason_pilot_v1_inputs as i

OUT=i.OUT


def split(usage,thinking=False,reasoning_content=''):
    usage=usage or {};total=usage.get('completion_tokens');details=usage.get('completion_tokens_details') or {}
    reason=details.get('reasoning_tokens');text=details.get('text_tokens')
    valid=lambda x:isinstance(x,int) and not isinstance(x,bool) and x>=0
    if valid(total) and valid(reason) and reason<=total:
        answer=total-reason
        convention='answer_only' if text==answer else 'includes_reasoning' if text==total else 'missing_or_other'
        return dict(reasoning_tokens=reason,answer_tokens=answer,output_tokens=total,
                    raw_text_tokens=text,text_tokens_convention=convention,split_source='completion_minus_reasoning')
    if valid(total) and not thinking and not reasoning_content:
        return dict(reasoning_tokens=0,answer_tokens=total,output_tokens=total,
                    raw_text_tokens=text,text_tokens_convention='thinking_disabled',split_source='thinking_disabled')
    return dict(reasoning_tokens=None,answer_tokens=None,output_tokens=total,
                raw_text_tokens=text,text_tokens_convention='unknown',split_source='unknown_not_estimated')


def build_summary():
    rows=[i.read(p) for p in (i.LOCAL/'runtime/responses').glob('*.json')]
    output=[]
    for row in rows:
        output.append(dict(cell_id=row['cell_id'],condition=row['config'],status=row['status'],
                           original_token_breakdown=row.get('token_breakdown'),usage=row.get('usage'),
                           corrected=split(row.get('usage'),row['config'] in ('TH','THL'),row.get('reasoning_content'))))
    stats={}
    for cond in i.CONDITIONS:
        group=[r for r in output if r['condition']==cond]
        fields={}
        for key in ('reasoning_tokens','answer_tokens','output_tokens'):
            values=[r['corrected'][key] for r in group if r['corrected'][key] is not None]
            fields[key]=dict(known_n=len(values),mean=statistics.mean(values) if values else None)
        stats[cond]=dict(completed=len(group),fields=fields,
                        conventions=dict(Counter(r['corrected']['text_tokens_convention'] for r in group)))
    return dict(at=datetime.now().astimezone().isoformat(),amendment_sha256=i.sha(OUT/'AMENDMENT.md'),
                api_calls=0,reference_values_read=False,conditions=stats,cells=output)


def atomic_json(path,data):
    tmp=path.with_name(path.name+'.tmp')
    with tmp.open('x') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)


def finalize():
    if not (OUT/'completion.json').exists() and not (OUT/'PAUSE_NOTE.md').exists():
        raise ValueError('Wait for workflow completion or stop before finalizing reports')
    data=build_summary();i.save(OUT/'token_usage_audit.json',data)
    lines=['# 用量字段核对（AMENDMENT）','',
           '原始usage完整保留；报告回答token使用completion_tokens−reasoning_tokens。没有读取参考、修改请求或改变任何门槛。','',
           '| 条件 | 已完成格 | 平均思考token | 平均回答token | 平均总输出token |','|---|---:|---:|---:|---:|']
    for cond,x in data['conditions'].items():
        def show(k):return '未知' if x['fields'][k]['mean'] is None else f'{x["fields"][k]["mean"]:.2f}'
        lines.append(f'| {cond} | {x["completed"]} | {show("reasoning_tokens")} | {show("answer_tokens")} | {show("output_tokens")} |')
    lines+=['','各字段已知分母、原始明细、原派生字段和修正字段见token_usage_audit.json。失败无usage仍为未知，保留预留，不从文字长度估计。']
    i.text(OUT/'TOKEN_USAGE.md','\n'.join(lines)+'\n')
    if (OUT/'scores.json').exists():
        import vsi_reason_pilot_v1_analysis as analysis
        archive=OUT/'pre_usage_amendment';archive.mkdir(exist_ok=True)
        names=('scores.json','paired_scores.json','README.md','RESULTS.sha256.json')
        for name in names:
            dest=archive/name
            if dest.exists():raise ValueError('Report amendment already applied; no overwrite')
            with dest.open('xb') as f:f.write((OUT/name).read_bytes())
        scores=i.read(OUT/'scores.json');rows=i.read(OUT/'paired_scores.json')
        before=i.canonical_sha(scores['by_task'])
        for row in rows:
            for c,value in row['conditions'].items():value['token_breakdown']=split(value.get('usage'),c in ('TH','THL'))
        attempts=[i.read(p) for p in (i.LOCAL/'runtime/attempts').glob('*.json')]
        scores['tokens']=analysis.token_summary(rows,attempts)
        scores['usage_amendment_sha256']=i.sha(OUT/'AMENDMENT.md')
        assert i.canonical_sha(scores['by_task'])==before
        atomic_json(OUT/'scores.json',scores);atomic_json(OUT/'paired_scores.json',rows)
        (OUT/'README.md').write_text(analysis.report(scores)+'\n用量字段按AMENDMENT核对，原派生报告完整保存在pre_usage_amendment/；全部MRA、差值、CI、判定保持一致。\n')
        atomic_json(OUT/'RESULTS.sha256.json',{n:i.sha(OUT/n) for n in ('scores.json','paired_scores.json','README.md')})
        i.save(OUT/'usage_amendment_validation.json',dict(by_task_sha256_before=before,
            by_task_sha256_after=i.canonical_sha(scores['by_task']),statistics_unchanged=True,raw_records_unchanged=True))
    print(json.dumps(data['conditions'],ensure_ascii=False))


if __name__=='__main__':
    if sys.argv[1]=='finalize':finalize()
    else:print(json.dumps(build_summary()['conditions'],ensure_ascii=False))
