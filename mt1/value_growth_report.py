"""V2.1 公司包的只读 V2.2 附页。"""
from .value_growth import sample, unavailable


def attach(pack, previous, work, at, cached):
    code = pack['code']
    data = sample(work.parent, code, at=at, cached=cached)
    pack['growth_research'] = data
    old = pack['valuation_model']
    lines = [
        f"原模型：{old['basis'] if old else '—'}；原证据时间 {pack['evidence_at'] or '—'}。",
        "V2.2 补证（公告日与本地可见时间分列，不回填冻结）：" +
        '；'.join(f"{k} {data['disclosures'].get(k, '')} / {v or '—'}"
                 for k, v in data['seen'].items() if not k.startswith('cache_')),
    ]
    if data['gaps']:
        return lines + ['V2.2 不可计算：' + '；'.join(data['gaps'])]
    shares = previous['post_freeze_shares']
    if not unavailable({'shares': shares.get('seen')}, at):
        pack['post_freeze_shares'] = shares
    if 'post_freeze' in previous:
        extra = previous['post_freeze']
        clocks = {k: extra['seen'].get(k) for k in
                  ('income', 'daily_basic', 'balancesheet', 'cashflow', 'fina_indicator')}
        clocks['consumer'] = previous.get('research_at')
        if not unavailable(clocks, at):
            pack['post_freeze'] = extra
            lines.append(f"V2.1 事后补证 {previous['research_at']}，正常化中档 "
                         f"{extra['relative']['mid']['value']:.2f} 元，非目标价。")
    data['limitations'] = ['缓存无卖方预测', '订单金额、新品独立销量及单价缺失',
                           '退出倍数与股权回报仅条件假设']
    if code == '688195.SH':
        lines.append('中报第21页10转4，1.2935→1.8109亿股，非新增摊薄；三季报稀释EPS 0.53。')
    lines.extend([
        '；'.join(data['limitations']),
        f"收盘 {data['price']:.2f} 元。收入/归母亿元，股数亿股，EPS与终值、现值为元。"
        "2029年末退出，零中间分红，终值=末年EPS×PE，现值=终值/(1+r)^(1102/365)。"
        "反推末年归母=收盘×(1+r)^(1102/365)×末年股数/PE，26桥接后等比插值。"
        "0%为静态。所需收入与所需利润率分别固定情景率和收入，不同时要求。",
    ])
    for name, s in data['cases'].items():
        scale, margin, units, mix, dg, de, dil = s['assumptions']
        rev, net = s['actual_9m']
        lines += [
            f"### {name}｜前三季实绩 {rev/1e8:.4f}/{net/1e8:.4f}，"
            f"Q4桥接 {s['q4_sales']/1e8:.4f}/{s['q4_profit']/1e8:.4f}",
            f"Q4锚×{scale}、归母率{margin}%；27–29量增{units}%、价及组合{mix}%，"
            f"毛利/四费差{dg}/{de}个百分点，年初新增{dil}%。"
            f"毛利率{s['gross']:.2%}、四费率{s['expense']:.2%}、其他{s['other']:.2%}、"
            f"税率{s['tax']:.2%}、少数占比{s['minority']:.2%}。",
        ]
        annual = ['|年度|收入|归母|归母率|股数|EPS|', '|---|---|---|---|---|---|']
        for y in s['path']:
            annual.append(f"|{y['year']}|{y['sales']/1e8:.3f}|{y['profit']/1e8:.3f}|"
                          f"{y['margin']:.2%}|{y['shares']/1e8:.5f}|{y['eps']:.3f}|")
        grid = ['|PE|回报|终值|现值|27/28/29所需归母|所需收入|所需归母率|盈利CAGR|',
                '|---|---|---|---|---|---|---|---|']
        for r in s['grid']:
            def series(field, divisor):
                return '/'.join(f'{v[field]/divisor:.2f}' for v in r['required'])
            grid.append(f"|{r['pe']}|{r['rate']:.0%}|{r['terminal']:.2f}|{r['pv']:.2f}|"
                        f"{series('profit', 1e8)}|{series('sales', 1e8)}|"
                        f"{series('margin', .01)}%|{r['profit_cagr']:.2%}|")
        lines += ['\n'.join(annual), '\n'.join(grid)]
    return lines
