"""Make the price-pilot report from frozen plans and saved receipts, without labels."""
from collections import Counter
import math

import routed_confirm_kimi_v1 as probe
import routed_confirm_kimi_v1_development as dev

OUT = probe.OUT
ARM = {'R': '看图 R_G32', 'RL': '同图加清单 R_G32+L'}


def report():
    plan, _ = dev.load()
    probe_record = probe.read(OUT/'MODEL_CHECK.json')
    gate = probe.read(OUT/'PILOT.json')
    pilot_ids = plan['pilot']
    lookup = {c['cell_id']: c for c in plan['cells']}
    cells = [lookup[n] for n in pilot_ids]
    records = {n: probe.read(OUT/'runtime'/'responses'/(n+'.json')) for n in pilot_ids}
    attempts = [probe.read(p) for p in sorted((OUT/'runtime'/'attempts').glob('*.json'))]
    pilot_attempts = [a for a in attempts if a['cell_id'] in pilot_ids]
    starts = {p.name for p in (OUT/'runtime'/'attempt_starts').glob('*.json')}
    ends = {p.name for p in (OUT/'runtime'/'attempts').glob('*.json')}
    probe.require(starts == ends, 'An attempt is still unsettled')
    expense = gate['expenses']
    probe.require(dev.evaluate_pilot(cells, records, expense) == gate, 'Gate replay differs')
    known = probe_record['budget']['known_usage_cny'] + sum(probe.money(a['usage']) or 0 for a in pilot_attempts)
    pending = probe_record['budget']['unknown_or_inflight_reserve_cny'] + sum(
        a['uncertain_reserve_microcny'] for a in pilot_attempts)/1e6
    probe.require(math.isclose(known, expense['known_cny'], abs_tol=1e-8)
                  and math.isclose(pending, expense['unknown_reserve_cny'], abs_tol=1e-8)
                  and 1 + len(pilot_attempts) == expense['attempts'], 'Published pilot costs differ')
    usages = [probe_record['usage']] + [a['usage'] for a in pilot_attempts if a['usage']]
    input_tokens = sum(u['prompt_tokens'] for u in usages)
    output_tokens = sum(u['completion_tokens'] for u in usages)
    cached = sum(u.get('prompt_tokens_details', {}).get('cached_tokens', 0) for u in usages)
    image_tokens = sum(u.get('prompt_tokens_details', {}).get('image_tokens', 0) for u in usages)
    reasons = Counter(r.get('finish_reason') for r in records.values() if r['status'] == 'ok')
    by_code = Counter(str(a.get('http_status')) if a.get('http_status') else a.get('error_type', 'unknown')
                      for a in pilot_attempts)
    totals = dict(scope='compatibility probe and ten pricing cells', http_attempts=expense['attempts'],
                  known_cny=expense['known_cny'], unknown_reserve_cny=expense['unknown_reserve_cny'],
                  exposure_cny=expense['exposure_cny'], cap_cny=30, input_tokens=input_tokens,
                  cached_input_tokens=cached, image_input_tokens=image_tokens, output_tokens=output_tokens,
                  retries=expense['automatic_retries'], pricing_attempts_by_status=dict(by_code),
                  pricing_final_finish_reason=dict(reasons), holdout_requests_to_date=0)
    probe.put(OUT/'PRICING_COSTS.json', totals)
    probe_path = OUT/'attempt.json'
    probe.require(probe.sha(probe_path) == probe_record['probe_attempt_sha256'], 'Model probe receipt differs')
    sealed = [probe_path, OUT/'PILOT.json']
    for n in pilot_ids:
        sealed.append(OUT/'runtime'/'responses'/(n+'.json'))
    for a in pilot_attempts:
        name = f"{a['cell_id']}_{a['attempt']}.json"
        sealed.extend(OUT/'runtime'/directory/name for directory in ('attempt_starts', 'attempts'))
    probe.put(OUT/'PRICING_SEAL.json', dict(development_questions=11, holdout_requests=0,
              reference_answers_accessed=False, files={str(f.relative_to(OUT)):probe.sha(f) for f in sealed}))

    def cost(value):
        return '缺少可估价用量' if value is None else f'¥{value:.4f}'

    def avg(value):
        return '—' if value is None else f'{value:,.2f}'

    price_failed = 'price_gate' in gate['stop_reasons']
    parse_failed = 'parse_gate' in gate['stop_reasons']
    network_failed = 'terminal_transport_gate' in gate['stop_reasons']
    unparsed = sum(r['status'] == 'ok' and dev.official_parse(r, c) is None for c in cells
                   for r in [records[c['cell_id']]])
    received = gate['received']
    ratio = gate['parse_failure_rate']
    ratio_text = '无法计算' if ratio is None else f'{100*ratio:.1f}%'
    passed = lambda failed: '触发停止' if failed else '通过'
    cost_on = cost(gate['total_cny_if_lists_enabled'])
    cost_off = cost(gate['total_cny_if_lists_disabled'])
    pilot_status = '通过' if gate['passed'] else '已按冻结规则停止'
    check = probe_record['checks']
    probe.require(probe_record['passed'] and all(v['status'] == 'pass' for v in check.values()),
                  'Cannot produce a pricing report for an ineligible model')
    shared = [
        f"兼容性探测使用开发题 {probe_record['qid']}。百炼北京返回的模型字段为 `{probe_record['returned_model']}`。"
        f"HTTP {check['a']['http_status']}，客户端核对并发送 {check['a']['request_images']} 张冻结图，"
        f"响应报告 {check['a']['provider_image_tokens']:,} 个图像 token，未回显图像张数。"
        f"官方解析器从最终回答读出 {check['b']['parsed_final_answer']}，结束原因为 `{check['a']['finish_reason']}`。"
        '发送 `enable_thinking=false` 后，'
        '回复的独立推理字段为空，最终答案另附简短解释。服务接受 `temperature=0`、`top_p=1`，未回显采样参数。',
        '',
        f'定价试跑使用 10 道不同的开发题，其中面积 2 道、尺寸 8 道。试跑{pilot_status}。',
        '',
        '| 冻结门槛 | 实测或估算 | 判定 |',
        '|---|---:|---|',
        f'| 整轮预计费用 ≤ ¥26（启用尺寸清单时） | {cost_on} | {passed(price_failed)} |',
        f"| 收到的回答中无法解析或截断的比例 ≤ 5% | {gate['invalid_or_truncated']}/{received}（{ratio_text}） | {passed(parse_failed)} |",
        f"| 定价试跑终结性链路失败 ≤ 2 格 | {gate['terminal_transport_failures']}/10 | {passed(network_failed)} |",
        '',
        '| 条件 | 收到可计价的回答 / 计划 | 平均输入 token | 平均输出 token | 按 usage 估算的每次均价 |',
        '|---|---:|---:|---:|---:|',
    ]
    for arm, name in ARM.items():
        g = gate['arms'][arm]
        shared.append(f"| {name} | {g['with_usage']}/{g['pilot_cells']} | {avg(g['mean_input_tokens'])} | "
                      f"{avg(g['mean_output_tokens'])} | {cost(g['mean_cost_cny'])} |")
    shared.extend([
        '',
        f'按相同实测均价，若最终不启用尺寸清单，整轮预计 {cost_off}。'
        '两种估算均计入已发生的探测与试跑、剩余 220 个开发校准格和 386 个留出基线格。'
        '启用清单会增加 145 个留出请求。',
        '',
        f"截至定价试跑结束，探测和定价合计 {expense['attempts']} 次 HTTP 尝试，自动重试 "
        f"{expense['automatic_retries']} 次。累计输入 {input_tokens:,} tokens（其中缓存 {cached:,}），"
        f"输出 {output_tokens:,} tokens。已知用量折算 ¥{expense['known_cny']:.6f}，"
        f"未知预留 ¥{expense['unknown_reserve_cny']:.6f}，硬上限 ¥30。"
    ])
    if not gate['passed']:
        shared.extend(['', '本轮在开发集定价阶段结束。留出集调用为 0，开发集和留出集参考答案读取均为 0。'
                       '面积系数、尺寸附清单的收益及启用决定、两批留出 MRA、假设检验和三模型对照均未产生。'])
    lines = ['# Kimi 定价试跑', '', *shared, '', '## 逐题解析和传输', '',
             f"收到 {received} 个回答，其中 {unparsed} 个未能解析，"
             f"{reasons.get('length', 0)} 个截断，按二者并集计入门槛。解析直接使用历史 VSI 首词解析器。", '',
             '| 开发题 | 条件 | 尝试次数 | 输入 / 输出 token | 结束原因 | 解析结果 |',
             '|---:|---|---:|---:|---|---|']
    for c in cells:
        r = records[c['cell_id']]
        u = r['usage'] or {}
        value = dev.official_parse(r, c) if r['status'] == 'ok' else None
        if r['status'] != 'ok':
            parsed = '链路失败'
        elif value is None:
            first = probe.official.fuzzy_matching(r.get('answer') or '')
            first = ' '.join(first.split())[:45].replace('|', '&#124;').replace('`', '&#96;')
            parsed = f'无法解析（首词 `{first}`）' if first else '无法解析（空）'
        else:
            parsed = str(value)
        lines.append(f"| {c['qid']} | {ARM[c['arm']]} | {r['attempts']} | "
                     f"{u.get('prompt_tokens', '—')} / {u.get('completion_tokens', '—')} | "
                     f"{r.get('finish_reason') or '—'} | {parsed} |")
    lines.extend(['', '按返回 usage 的未缓存输入、缓存输入和输出分别以每百万 token ¥4、¥0.8、¥21 计价。'
                  '估算沿用本轮两种输入的实测均价，纳入已发生的未知预留。后续重试的次数和费用尚未知。'
                  '金额按返回用量估算。[百炼 Kimi 模型卡](https://help.aliyun.com/zh/model-studio/kimi-k2-5)',
                  '', '抽样、费用决策及复用规则见 [冻结的校准计划](CALIBRATION_PLAN.md)。'
                  '各次请求的开始、响应和预算记录见 [运行记录](runtime/)。'])
    probe.put(OUT/'PILOT.md', ('\n'.join(lines)+'\n').encode())
    if not gate['passed']:
        readme = ['# routed_confirm_kimi_v1', '', *shared, '',
                  '逐题解析、结束原因与费用口径见[定价试跑记录](PILOT.md)。'
                  '两批数据的历史使用记录见[数据披露](DISCLOSURE.md)。']
        probe.put(OUT/'README.md', ('\n'.join(readme)+'\n').encode())


if __name__ == '__main__':
    report()
