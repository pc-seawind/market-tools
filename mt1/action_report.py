"""Local report integration only. No cloud publishing or production edits."""
from pathlib import Path
from .action_loop import read,write,weekly
from .timing_cli import file_hash


def idempotent_write(path, text):
    path=Path(path)
    if path.exists():
        if path.read_text()!=text:raise ValueError('report_path_already_has_different_content')
    else:write(path,text)


def compose(first,second,company,manifest,out):
    receipt, _ = compose_with_state(first,second,company,manifest,out)
    return receipt


def major_signals(s):
    """Render decisions, not the archived signal-card implementation."""
    reasons = {
        'frozen_breakout_trigger': '收盘确认了突破',
        'frozen_pullback_trigger': '回调后重新企稳',
        'initial_structure_invalidated': '收盘跌破此前支撑',
        'registered_breakout_failed': '此前突破失效',
        'ATR_trailing_close_breach': '收盘跌破移动保护线',
        'ATR_trailing_close_breach_frozen_previous_line': '收盘跌破已登记保护线',
    }
    signals = {'BUY': '触发模拟买入信号', 'SELL': '触发模拟卖出信号'}
    lines = []
    for card in s['cards']:
        action = card['action']
        if action not in signals or (card.get('change') or {}).get('from') == action:
            continue
        label = card.get('name') or card['code']
        explanation = '、'.join(dict.fromkeys(reasons[key] for key in card['reasons'] if key in reasons))
        date = f"（{card['quote_date']}）" if card.get('quote_date') else ''
        lines.append(f"- {label}{date}：{signals[action]}" + (f'，{explanation}。' if explanation else '。'))
    if not lines:
        return ''
    title = '**技术策略新增信号（模拟，不是实盘）**'
    if s['synthetic']:
        title = '**技术策略新增信号（合成演示，非真实行情）**'
    return title + '\n' + '\n'.join(lines) + '\n'


def report_sections(first, second, company, *, morning=False, tracking=None):
    third = Path(company).read_text()
    watched = {}
    if tracking:
        for r in tracking['recommendation_watchlist'] + tracking['watch']:
            label = '推荐关注' if r['state'] == 'recommended' else '研究观察'
            due = r['next_review']
            if due:
                from .review_time import CN, instant
                label += ' · ' + instant(due).astimezone(CN).strftime('%m/%d %H:%M') + ' 复核'
            if r['review_overdue']:
                label += '（已到期）'
            watched[r['code']] = (r['name'], label)
    if morning:
        from json import loads
        stocks = loads(third)
        rows = ['**个股涨跌预判**', '|个股|方向|一句依据|', '|---|---|---|']
        seen = set()
        for stock in stocks:
            code = stock['code']
            if code in seen:
                raise ValueError('早报预判表重复标的：' + code)
            seen.add(code)
            cells = [f"{stock['name']}（{code}）", stock['direction'], stock['basis']]
            if code in watched:
                cells[0] += ' · ' + watched[code][1]
            rows.append('|' + '|'.join(' '.join(value.split()).replace('|', '／') for value in cells) + '|')
        for code, (name, label) in watched.items():
            if code not in seen:
                rows.append(f'|{name or code}（{code}） · {label}|待判断|—|')
        third = '\n'.join(rows) + '\n'
    elif watched:
        third += '\n\n**价值研究复核**\n' + '；'.join(
            f'{name or code}：{label}' for code, (name, label) in watched.items()) + '。'

    if tracking and tracking.get('priority'):
        from .value_priority import describe
        third += '\n\n' + describe(tracking['priority'])
    if tracking and tracking.get('financial_audit'):
        third += '\n\n' + tracking['financial_audit']['text']
    if tracking and tracking.get('windows'):
        from .value_forward import render_windows
        third += '\n\n' + render_windows(tracking['windows'])
    return '\n\n'.join((Path(first).read_text(), Path(second).read_text(), third))


def compose_with_state(first,second,company,manifest,out,*,sections=None):
    m=read(manifest);base=Path(manifest).parent
    result_path=base/m['result']['path']
    r=read(result_path)
    text=report_sections(first,second,company) if sections is None else sections
    signals=major_signals(r)
    if signals:
        text+='\n\n'+signals
    from .ta_consumer import consume
    from .action_loop import now
    research=consume(now())
    # Keep the TA audit artifact, not a second stock table in the user report.
    review_path=Path(out).with_suffix('.research.md')
    idempotent_write(review_path,research['markdown'])
    idempotent_write(out,text)
    receipt={'publication_optional_spans':[],'research':{k:v for k,v in research.items() if k!='markdown'},
             'research_archive':str(review_path),'out':str(out),'sha256':file_hash(out),'technical_manifest':str(manifest),
             'manifest_sha256':file_hash(manifest),'source_sections':{str(p):file_hash(p) for p in (first,second,company)},
             'source_kind':'SYNTHETIC_ONLY' if r['synthetic'] else 'real_current_readonly_collection',
             'not_published':True}
    from .action_loop import dump
    idempotent_write(str(out)+'.receipt.json',dump(receipt)+'\n')
    return receipt, r


def weekly_markdown(w):
    lines=['**技术信号模拟周报**',
           '合成演示，所有行情/成交均非真实。' if w['synthetic'] else '以下为模拟，不是实盘或个人盈亏。',
           '|规则版本|本周买入／卖出信号|未执行信号|模拟持仓／退出|完成往返样本|已完成样本的模拟净收益范围|',
           '|---|---|---|---|---|---|']
    for v,r in w['versions'].items():
        returns=r['net_returns']
        observed=f'{min(returns):.1%} 至 {max(returns):.1%}' if returns else '无已完成样本'
        lines.append(f"|{v}|{r['BUY']}/{r['SELL']}|{len(r['cross_week_pending'])}|{len(r['positions'])}/{len(r['exits'])}|{r['effective_round_trips']}|{observed}|")
    lines+=['','以上不代表策略有效性。逐笔记录、费用假设和未执行原因留档。']
    return '\n'.join(lines)+'\n'

def publish_weekly(root,asof,out):
    from .action_loop import dump
    w=weekly(root,asof);idempotent_write(out,dump(w)+'\n')
    from .ta_consumer import consume
    research=consume(asof)
    from .action_loop import dump
    idempotent_write(str(out)+'.research-receipt.json',dump({k:v for k,v in research.items() if k!='markdown'})+'\n')
    idempotent_write(str(out)+'.research.md',research['markdown'])
    md=str(out)+'.md';idempotent_write(md,weekly_markdown(w))
    return {'json':str(out),'json_sha256':file_hash(out),'markdown':md,'markdown_sha256':file_hash(md),'not_published':True}
