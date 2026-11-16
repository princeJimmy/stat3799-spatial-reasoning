"""Render the revised pricing, final or budget-stop report from the saved receipts."""
import argparse
from collections import Counter
from statistics import mean

import routed_confirm_kimi_v1_revised as r
import routed_confirm_kimi_v1_calibration as cal
import routed_confirm_kimi_v1_confirmation as conf

pt,ci=cal.pt,cal.ci


def as_text(lines):
    return ('\n'.join(lines)+'\n').encode()


def pricing():
    p=r.AM/'PILOT.json';r.verify_sidecar(p)
    g=r.read(p)
    rows=['# 修订后的 Kimi 定价试跑','',
          '使用原来 10 道开发题和对应的 6 个看图、4 个附清单条件。旧响应只在原记录中保留。以下数字不使用参考答案。','',
          '| 门槛 | 实际 |','|---|---:|',f"| 无法解析或截断 ≤ 1 格 | {g['invalid_or_truncated']}/10 |",
          f"| 终结性链路失败 ≤ 2 格 | {g['terminal_transport_failures']}/10 |",
          f"| 启用清单时整轮预计费用 ≤ ¥38 | {price(g['enabled_estimate_cny'])} |",'',
          f"试跑{'通过' if g['passed'] else '停止'}。不启用清单的整轮估价 {price(g['disabled_estimate_cny'])}。"
          f"原空格解析器有 {g['legacy_invalid_or_truncated']} 格无法解析或截断。",'',
          '| 开发题 | 条件 | 尝试 | 输入 / 输出 token | 主解析 | 原解析 | 截断 |',
          '|---:|---|---:|---:|---:|---:|---|']
    for row in g['cells']:
        u=row['usage'] or {}
        a,b=(row[k] if row[k] is not None else '—' for k in ('primary','original'))
        rows.append(f"| {row['qid']} | {row['arm']} | {row['attempts']} | {u.get('prompt_tokens','—')} / "
                    f"{u.get('completion_tokens','—')} | {a} | {b} | {'是' if row['truncated'] else '否'} |")
    rows+=['','看图与附清单各以本组实测均价外推，包含已有费用与未知预留。预计费用按请求实际返回的 usage 计算。']
    r.put(r.AM/'PILOT.md',as_text(rows))
    return g


def price(n):
    return '不可估' if n is None else '¥'+f'{n:.4f}'


def model_intro():
    check=r.read(r.OUT/'MODEL_CHECK.json')
    r.require(check['passed'] and check['returned_model']=='kimi-k2.5','Model check differs')
    return ('模型为百炼北京返回的 `kimi-k2.5`。兼容性检查 HTTP 200，客户端发送 32 张图，响应报告 8,576 个图像 token，'
            '最终回答可解析，结束原因为 stop。关闭思考后未返回独立推理内容，接口接受 temperature=0 与 top_p=1，未回显采样值。')


def cost_line(b):
    return (f"原始与修订运行累计 {b['http_attempts']} 次 HTTP 尝试，自动重试 {b['retries']} 次，"
            f"已返回输入 {b['input_tokens']:,}、输出 {b['output_tokens']:,} tokens。已知用量估价 ¥{b['known_cny']:.6f}，"
            f"未知预留 ¥{b['unknown_cny']:.6f}，预算占用 ¥{b['exposure_cny']:.6f} / ¥42。")


def publish_readme(lines):
    # The pre-amendment README remains byte-identical in amended/original_stop/.
    p=r.AM/'original_stop/README.md'
    r.require(p.exists(),'Missing archived original README')
    r.put(r.OUT/'README.md',as_text(lines),mutable=True)


def final():
    g=pricing()
    r.verify_sidecar(conf.PRED)
    sc=r.read(r.OUT/'scores.json');v=sc['calibration'];primary=sc['analyses']['primary']
    r.require(sc['prediction_sha256']==r.sha(conf.PRED) and r.costs()==sc['cost'],'Costs or sealed predictions differ')
    size=v['primary']['size'];coef=v['coefficient'];enabled=v['enable_size_list']
    lines=['# routed_confirm_kimi_v1','',model_intro(),'',
        f"修订试跑收到 {g['received']}/10 个回答，无法解析或截断 {g['invalid_or_truncated']} 格，终结性链路失败 "
        f"{g['terminal_transport_failures']} 格，含清单时整轮估价 {price(g['enabled_estimate_cny'])}。",'',
        f"开发集面积系数 **{coef:.8f}**（有效 {v['primary']['area']['n_valid']}/14）。尺寸题配对 {size['n']}/108，"
        f"附清单减看图 **{pt(size['difference'],True)} 分**，按题 95% CI {ci(size['ci95'])}。"
        f"按预定门槛，尺寸附清单**{'启用' if enabled else '不启用'}**。",
        '', 'MRA 以 0–100 分表示，每行基线和路由器使用同一批可配对题。第一批使用 R_G32，第二批使用 R_U32。','',
        '| 批次 | 题型 | 配对 / 计划 | 看图 MRA | 路由器 MRA | 增益 |','|---|---|---:|---:|---:|---:|']
    for group in ('1','2'):
        for h,task in conf.TASKS.items():
            a=primary['by_task'][group][h]
            lines.append(f"| {group} | {conf.NAMES[task]} | {a['n']}/{a['eligible']} | {pt(a['baseline'])} | "
                         f"{pt(a['router'])} | {pt(a['difference'],True)} |")
    lines+=['','| 假设 | 第一批差值 [题级 95% CI] | Holm p | 场景 95% CI | 第二批差值 [题级 95% CI] | Holm p | 场景 95% CI | 固定效应合并 [95% CI] |',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    for h,meta in primary['pooled'].items():
        cells=[h+' '+conf.NAMES[conf.TASKS[h]]]
        for group in ('1','2'):
            a=primary['primary'][group][h]
            cells.extend([pt(a['difference'],True)+' '+ci(a['ci95']),f"{a['p_holm']:.4f}",ci(a['scene_ci95'])])
        cells.append(pt(meta['estimate'],True)+' '+ci(meta['ci95']) if meta['estimable'] else '不可估')
        lines.append('| '+' | '.join(cells)+' |')
    lines+=['', '各模型均在该行三者共同可配对的题上计算。单元格依次为看图 MRA / 路由器 MRA / 增益。','',
            '| 批次 | 题型 | 共同题数 | Kimi K2.5 | Qwen3-VL-Plus | Qwen3.6-Plus |','|---|---|---:|---:|---:|---:|']
    for row in sc['three_models']:
        cells=[str(row['group']),conf.NAMES[row['task']],str(row['n'])]
        for name in ('Kimi','q3','q36'):
            m=row['models'][name];cells.append(pt(m['R'])+' / '+pt(m['route'])+' / '+pt(m['gain'],True))
        lines.append('| '+' | '.join(cells)+' |')
    lines+=['','Kimi 提示比两种千问模型多一句仅输出数字的格式要求。千问预测来自较早的运行。','',
            '| 批次 | 距离候选 | 配对题数 | 看图 MRA | C1 MRA | 增益 [题级 95% CI] |','|---|---|---:|---:|---:|---:|']
    for group in ('1','2'):
        for mode,name in [('unique','唯一匹配'),('multiple','多实例'),('unmatched_or_rejected','无候选或未匹配')]:
            a=primary['distance_groups'][group][mode]
            lines.append(f"| {group} | {name} | {a['n']} | {pt(a['baseline'])} | {pt(a['router'])} | "
                         f"{pt(a['difference'],True)} {ci(a['ci95'])} |")
    for group,entry in sc['coverage'].items():
        desc=[f"{conf.NAMES[t]} {p['covered']}/{p['n']}（{p['covered']/p['n']:.1%}）" for t,p in entry.items()]
        lines+=['',f"第 {group} 批工具覆盖："+'，'.join(desc)+'。']
    lines+=['','**原空格解析器敏感性分析**。使用相同 Kimi 原始输出、主分析冻结的面积系数和尺寸清单决定。','',
            '| 假设 | 第一批差值 [题级 95% CI] | Holm p | 第二批差值 [题级 95% CI] | Holm p | 合并 [95% CI] |',
            '|---|---:|---:|---:|---:|---:|']
    sensitivity=sc['analyses']['original']
    for h,meta in sensitivity['pooled'].items():
        cells=[h+' '+conf.NAMES[conf.TASKS[h]]]
        for group in ('1','2'):
            a=sensitivity['primary'][group][h]
            cells.extend([pt(a['difference'],True)+' '+ci(a['ci95']),f"{a['p_holm']:.4f}"])
        cells.append(pt(meta['estimate'],True)+' '+ci(meta['ci95']) if meta['estimable'] else '不可估')
        lines.append('| '+' | '.join(cells)+' |')
    lines+=['',cost_line(sc['cost']), '',
        f"开发终结性链路失败 {len(v['primary']['transport_failures'])} 格，留出终结失败 {len(sc['exclusions'])} 格。"
        '未能解析的回答在其条件中记 0 分。首个修订进程在本地写入请求清单时退出，当时尚未发出请求。',
        '', '逐题预测及剔除清单见 [封存预测](amended/predictions.json) 和 [链路排除](amended/exclusions.json)。'
        '历史数据使用情况见 [披露](DISCLOSURE.md)，开发校准见 [CALIBRATION.md](CALIBRATION.md)。']
    publish_readme(lines)


def stopped(phase):
    g=pricing() if (r.AM/'PILOT.json').exists() else None
    b=r.costs()
    plan,_=r.load('formal' if phase=='formal' else 'development')
    records={name:r.engine.state(cell) for cell in plan['cells'] for name in [cell['cell_id']]}
    states=Counter(records.values())
    last=sorted(r.AM.glob('stop_*.json'))[-1]
    note=r.read(last)['checkpoint']
    lines=['# routed_confirm_kimi_v1','',model_intro(),'']
    if g:
        lines.append(f"修订试跑收到 {g['received']}/10，无法解析或截断 {g['invalid_or_truncated']} 格，链路终结失败 "
                     f"{g['terminal_transport_failures']} 格，预计含清单整轮 {price(g['enabled_estimate_cny'])}。")
    lines+=['',f"停止阶段 {phase}。成功 {states['ok']}，终结性链路失败 {states['transport_failure']}，"
            f"计划总格数 {len(records)}。"]
    if g and not g['passed']:
        lines.append('触发试跑门槛：'+', '.join(g['stop_reasons'])+'。')
    else:
        lines.append('运行记录的停止原因：'+str(note['reason'])+'。')
    if (r.OUT/'CALIBRATION.md').exists():
        c=r.read(cal.CAL);lines+=['',f"开发校准面积系数 {c['coefficient']:.8f}，"
               f"尺寸附清单{'启用' if c['enable_size_list'] else '不启用'}。"]
    lines+=['',cost_line(b),'','各阶段均按封存规则读取参考答案，未完成的留出集没有确证得分。']
    publish_readme(lines)
    r.put(r.AM/('stop_summary_'+phase+'.json'),dict(phase=phase,states=dict(states),cost=b,latest_stop=last.name))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('pricing','final','stopped'))
    parser.add_argument('phase',nargs='?',default='development')
    a=parser.parse_args()
    if a.action=='pricing':pricing()
    elif a.action=='final':final()
    else:stopped(a.phase)
