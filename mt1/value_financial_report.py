"""在冻结分母内审计真实财务事实。只读消费者不补采、不指派、不发布。"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .candidates import day
from .data import atomic_json
from .research_work import read
from .review_time import CN, instant
from .value_note_versions import as_of

LABELS = {
    'statements': '同期三表有原始行', 'full': '三表全字段且完整分页', 'notes': '附注原件',
    'normalized': '同期间标准化核心字段', 'adjusted_ebit': '调整EBIT', 'da': '折旧摊销',
    'delta_wc': '配对经营营运资本变动', 'fcff_inputs': '历史FCFF可核算',
    'proxy': '仅有CFO减购建代理', 'missing': '历史缺项且无代理', 'financial': '金融不适用',
    'bridge': '附注权益桥', 'shares': '直接总股数', 'dividend': '实施且派息日已到',
    'payment_confirmed': '核实支付', 'drivers': '经营驱动', 'forecasts': '盈利预测',
    'forward': '前瞻DCF条件输入', 'conflict': '存在冲突', 'paginated': '分页未完', 'failed': '采集失败',
}
CUTS = {'before': '冻结', 'after': '增补后'}


def flags(facts):
    f = facts['flags']
    return {**f, 'missing': not (f['financial'] or f['fcff_inputs'] or f['proxy'])}


def empty_counts():
    return {k: dict(total=0, **{cut: Counter(dict.fromkeys(LABELS, 0)) for cut in CUTS})
            for k in ('pool', 'hits')}


def describe(facts):
    """原公司包的摘要；金额均为元，总股数为股。"""
    f = facts['flags']
    h, b = facts['history'], facts['bridge']
    if f['financial']:
        status = '金融业，工业FCFF不适用'
    elif h:
        status = f"{h['period']} 历史FCFF {h['fcff']:,.2f}元"
        if 'fcff_after_bills' in h:
            status += (f"；另扣非现金背书购建 {h['noncash_purchase']:,.2f}元后"
                       f"为 {h['fcff_after_bills']:,.2f}元")
    elif f['proxy']:
        status = f"{facts['period']} 仅CFO减购建 {facts['proxy']:,.2f}元，不是FCFF"
    else:
        status = '历史FCFF缺项'
    if b:
        status += f"；{b['period']} 债减现等 {b['net_debt']:,.2f}元"
    if f['shares']:
        status += f"；直接总股本 {facts['shares']:,.0f}股"
    if facts['gaps']:
        status += '；待补：' + '、'.join(facts['gaps'])
    if facts['notes']:
        status += '；附注：' + '、'.join(n['source'] for n in facts['notes'])
    elif facts['sources']:
        status += '；来源：' + '、'.join(dict.fromkeys(s['api'] for s in facts['sources']))
    return status


def published_note(root, ready, code, at):
    """截点内取最新整版，不从人工底稿或别的版本拼补字段。"""
    directory = root / 'financial' / ready['scope_epoch'] / 'v25'
    path = directory / 'companies' / (code + '.json')
    if not path.exists():
        return None
    summary = read(directory / 'summary.json')
    cut = min(instant(at), instant(summary['at']))
    note = as_of(directory, 'companies/' + code + '.json', cut)
    price_day = day(ready['price_asof'])
    if note is None or price_day.isoformat() < summary['asof']:
        return None
    if note['ann_date'] and day(note['ann_date']) >= price_day:
        # 明确更正可晚于冻结价格日，只在公告、首见和登记后的补证截点展示。
        if not note.get('replaces') or day(note['ann_date']) > cut.astimezone(CN).date():
            return None
    label = dict(origin_asof=summary['asof'], frozen_at=summary['frozen_at'])
    if 'at_basis' in note:
        label['at_basis'] = note['at_basis']
    if not note['first_seen_at'] or not note['ann_date']:
        return dict(label, at=note['at'], status=note['status'], gaps=note['gaps'])
    if instant(note['first_seen_at']) > cut:
        return None
    return dict(note, **label)


def _note_line(note):
    clock = note.get('at_basis', '登记')
    parts = [f"V2.5独立补证（{note['origin_asof']}冻结，{note['at']}{clock}，非推荐）：{note['status']}"]
    if note.get('history'):
        h = note['history']
        parts.append(f"{note['period']} 半年累计历史FCFF {h['fcff']:,.2f}元")
        if 'fcff_after_bills' in h:
            parts.append(f"另扣背书购建 {h['noncash_purchase']:,.2f}元后 {h['fcff_after_bills']:,.2f}元")
    elif note.get('proxy') is not None:
        parts.append(f"{note['period']} 半年累计CFO减购建 {note['proxy']:,.2f}元，不是FCFF")
    if h := note.get('conditional_history'):
        parts.append(f"仅条件试算（{note['classification']['assumption']}）："
                     f"半年FCFF {h['fcff']:,.2f}元，不计入已核算历史")
    if d := note.get('noncash_debt_purchase'):
        parts.append(f"p{d['page']} {d['row']} {d['value']:,.2f}元，{d['note']}")
    if note.get('bridge') and note['bridge']['net_debt'] is not None:
        parts.append(f"{note['period']} 债减现等 {note['bridge']['net_debt']:,.2f}元")
    if note['gaps']:
        parts.append('待补：' + '、'.join(note['gaps']))
    if note.get('source'):
        parts.append(f"原件：{note['source']}（公告 {note['ann_date']}，首见 {note['first_seen_at']}）")
    return '；'.join(parts)


def company_line(pack):
    lines = []
    if 'financial_error' in pack:
        lines.append('财务证据读取失败：' + pack['financial_error'])
    elif 'financial_facts' in pack:
        lines.append('财务研究（不回填冻结）：' + describe(pack['financial_facts']))
    if 'note_error' in pack:
        lines.append('V2.5补证读取失败：' + pack['note_error'])
    elif 'note_research' in pack:
        lines.append(_note_line(pack['note_research']))
    if 'recheck_research' in pack:
        lines.append(pack['recheck_research']['text'])
    for key in ('condition_research', 'capital_research', 'observation_research'):
        if key in pack:
            lines.append(pack[key]['text'])
    if 'outlook_research' in pack:
        lines.append(pack['outlook_research']['text'])
    if lines:
        return '；'.join(lines)


def _issues(label, state):
    history = state['history']
    recovered = sum(bool(r['recovered_at']) for r in history)
    details = []
    for kind, title in [('failed', '未恢复'), ('paginated', '分页未完')]:
        for row in state[kind]:
            scope = ''
            if label == '截面':
                scope = '实施日 ' if row['api'] == 'dividend' else '行情日 '
            error = '：' + row['error'] if kind == 'failed' else ''
            details.append(f"{row['api']} {scope}{row['key']} {title}{error}")
    text = (f"{label}请求：未恢复 {len(state['failed'])}，分页未完 {len(state['paginated'])}；"
            f"历史失败 {len(history)} 次，已恢复 {recovered} 次。")
    return text + '；'.join(details)


def render_material(summary):
    lines = [
        f"**财务研究｜{summary['asof']} 冻结 → {summary['at']} 补证，不回填、不重排**"
    ]
    for key, label in [('pool', '全池'), ('hits', 'V2命中')]:
        g = summary[key]
        lines.append(f"{label} {g['total']} 家：" + '，'.join(
            f"{title} {g['before'][k]}→{g['after'][k]}" for k, title in [
                ('full', '三表全字段'), ('fcff_inputs', '历史FCFF'), ('proxy', '仅代理'),
                ('bridge', '权益桥'), ('forward', '前瞻条件输入'),
            ]
        ) + '。')
    latest = summary['pool']['after']
    if 'sections' in summary:
        lines.append(_issues('截面', summary['sections']['after']))
        lines.append(_issues('逐股', summary['collection']['after']))
        counts = f"逐股未恢复 {latest['failed']} 家，逐股分页未完 {latest['paginated']} 家"
    else:
        counts = f"采集失败 {latest['failed']}，分页未完 {latest['paginated']}"
    lines.append(f"增补后：{counts}，数值冲突 {latest['conflict']}，金融不适用 {latest['financial']} 家。")
    if summary['gaps']['after']:
        common = Counter(summary['gaps']['after']).most_common(2)
        lines.append('主要缺项（可重叠）：' + '；'.join(f'{k} {n}家' for k, n in common))
    return '\n\n'.join(lines)


def audit_text(summary, rows):
    lines = [render_material(summary), '', f"冻结时钟 {summary['frozen_at']}。"
             '以同批候选、冻结行业（stock_basic.industry）及 V2 四路去重命中作分母，按各来源公告和实际首见截取。'
             '原始行包括窄表，不等于全表。全表按最新共同报告期所需响应列齐全计，列存在不代表有值。'
             '标准化要求至少一期同时有营业利润、'
             '固定资产等折旧、现金购建、货币资金，不代表附注完整。'
             '金融单列。历史FCFF、仅代理、缺项无代理、金融四类互斥。'
             '股数为行情直接值，非按总市值倒推；派息到日不等于已核实支付。'
             '前瞻只计已登记专属条件输入，不等于无假设估值。', '',
             '|指标（家）|全池冻结|全池增补后|V2命中冻结|V2命中增补后|',
             '|---|---:|---:|---:|---:|']
    for field, label in LABELS.items():
        values = [summary[k][cut][field] for k in ('pool', 'hits') for cut in CUTS]
        lines.append('|' + label + '|' + '|'.join(map(str, values)) + '|')
    lines.extend(['', '**按合并口径复算（人民币元，年初累计）**',
                  '历史FCFF=调整EBIT×(1−税率)+折摊−购建−使用权新增−(期末经营营运资本−期初经营营运资本)。'
                  '税率为经营税代理。净债以债减现金等价物列示，不认定可全额调拨或全属超额。'])
    for code, row in rows.items():
        facts = row['after']
        h, b = facts['history'], facts['bridge']
        lines.extend(['', f"**{code} {row['name']}｜{h['period']}**",
                      f"EBIT {h['ebit']:,.2f}，税率 {h['tax']:.6%}；"
                      f"税后 {h['nopat']:,.2f} + {h['da']:,.2f} − {h['capex']:,.2f} − "
                      f"{h['lease']:,.2f} − ({h['end_wc']:,.2f} − {h['start_wc']:,.2f}) "
                      f"= {h['fcff']:,.2f}。"])
        if b:
            lines.append(f"{b['period']} 净债：{b['debt']:,.2f} − {b['cash']:,.2f} = {b['net_debt']:,.2f}；"
                         f"少数权益 {b['nci']:,.2f}，非经营资产 {b['nonop']:,.2f}。")
        lines.extend(f"{n['source']}（公告 {n['ann_date']}，首见 {n['first_seen_at']}）。{n['basis']}"
                     for n in facts['notes'])
        if facts['gaps']:
            lines.append('待补：' + '；'.join(facts['gaps']))
    lines.extend(['', '**行业分母｜冻结 → 增补后（家）**', '',
                  '|行业|全池/命中|全表|标准化|历史FCFF|仅代理|权益桥|直接股数|到日分红|前瞻条件|',
                  '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|'])
    for industry, groups in summary['industries'].items():
        for key in ('pool', 'hits'):
            g = groups[key]
            label = '全池' if key == 'pool' else '命中'
            cells = [f"{g['before'][k]}→{g['after'][k]}" for k in (
                'full', 'normalized', 'fcff_inputs', 'proxy', 'bridge', 'shares', 'dividend', 'forward')]
            lines.append(f"|{industry}|{label} {g['total']}|" + '|'.join(cells) + '|')
    lines.extend(['', '完整行业指标见 industries.csv；逐股前后对照及缺项见 companies.csv；'
                  '每股原值、来源、时钟及适用性见 facts.jsonl。'])
    return '\n'.join(lines) + '\n'


def write_audit(target, rows, asof, frozen_at, at, *, sections=None):
    """Publish under a fresh audit id; the coordinator alone advances latest.json."""
    target.mkdir(parents=True, exist_ok=True)
    groups = defaultdict(empty_counts)
    totals = empty_counts()
    gaps = {cut: Counter() for cut in CUTS}
    collection = {cut: dict(failed=[], paginated=[], history=[]) for cut in CUTS}
    examples, histories = [], {}
    with (target / 'companies.csv').open('w', encoding='utf-8-sig', newline='') as out, \
            (target / 'facts.jsonl').open('w') as detail:
        writer = csv.writer(out)
        keys = [title + '·' + label for title in CUTS.values() for label in LABELS.values()]
        writer.writerow(['代码', '名称', '行业', '命中V2', *keys, '冻结缺项', '增补后缺项', '三表期末',
                         '历史期末', '历史FCFF元', '债减现等元', 'CFO减购建元', '直接股数', '来源及首见'])
        for code, row in rows.items() if isinstance(rows, dict) else rows:
            facts = row['after']
            status = {cut: flags(row[cut]) for cut in CUTS}
            for key in (('pool', 'hits') if row['hit'] else ('pool',)):
                for counts in (totals[key], groups[row['industry']][key]):
                    counts['total'] += 1
                    for cut in CUTS:
                        counts[cut].update(status[cut])
            for cut in CUTS:
                gaps[cut].update(row[cut]['gaps'])
                for key, issues in row[cut].get('collection', {}).items():
                    collection[cut][key].extend(issues)
            h, b = facts['history'], facts['bridge']
            if h:
                histories[code] = row
                examples.append(f"{code} {row['name']}：" + describe(facts))
            writer.writerow([
                code, row['name'], row['industry'], int(row['hit']),
                *(int(status[cut][k]) for cut in CUTS for k in LABELS),
                *('；'.join(row[cut]['gaps']) for cut in CUTS), facts['period'],
                h and h['period'], h and h['fcff'], b and b['net_debt'], facts['proxy'], facts['shares'],
                '；'.join(f"{s['source']} @ {s['first_seen_at']}" for s in facts['sources']),
            ])
            detail.write(json.dumps(dict(code=code, **row), ensure_ascii=False, allow_nan=False) + '\n')
    industries = dict(sorted(groups.items()))
    with (target / 'industries.csv').open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['行业', '分组', '分母', *keys])
        for industry, stats in industries.items():
            for key, label in [('pool', '全池'), ('hits', 'V2命中')]:
                g = stats[key]
                writer.writerow([industry, label, g['total'], *(g[c][k] for c in CUTS for k in LABELS)])
    summary = dict(asof=asof, frozen_at=frozen_at, at=at, gaps=gaps, examples=examples,
                   industries=industries, **totals)
    if sections is not None:
        summary.update(sections=sections, collection=collection)
    (target / 'audit.md').write_text(audit_text(summary, histories))
    atomic_json(target / 'summary.json', summary)
    return summary


def material(root, epoch, *, note_at=None, outlook=None, research_at=None):
    """Read the published audit once, never rebuild the population on a report path."""
    pointer = root / 'financial' / epoch / 'latest.json'
    if not pointer.exists():
        return None
    try:
        entry = read(pointer)
        summary = read(Path(entry['path']) / 'summary.json')
        text = '\n\n'.join([render_material(summary), *summary['examples'][:2]])
        result = dict(scope_epoch=epoch, path=entry['path'], text=text, **summary)
    except (OSError, ValueError, KeyError) as exc:
        return dict(error=str(exc), text=f'财务证据读取失败：{exc}')
    notes = pointer.parent / 'v25' / 'summary.json'
    if notes.exists():
        try:
            study = as_of(notes.parent, notes.name, note_at)
            if study is not None:
                result['text'] += '\n\n' + study['text']
                result['note_audit'] = study
        except (OSError, ValueError, KeyError) as exc:
            result['note_error'] = str(exc)
            result['text'] += f'\n\nV2.5补证读取失败：{exc}'
    if outlook is not None and 'recheck' in outlook and 'note_audit' in result:
        from .value_outlook_report import visible_view
        view = visible_view(outlook, epoch, result['note_audit']['asof'], research_at)
        if view is not None:
            result['recheck'] = view['recheck']
            if isinstance(view.get('observation'), dict):
                result['observation'] = view['observation']
            if 'condition' in view:
                result.update(condition=view['condition'], capital=view['capital'],
                              outlook=dict(codes=view['codes'], items=view['items']))
            result['text'] += '\n\n' + view['recheck']['text']
    return result


def replay(dest, codes, note_at=None, outlook=None):
    """Isolated real readers, without research-work run ids or publication side effects."""
    from .action_integration import value_material
    from .action_report import report_sections
    from .value_daily import ROOT
    from .value_shadow import company_pack

    if dest.resolve().is_relative_to(ROOT):
        raise ValueError('研究报告须另存至正式数据根目录外')
    dest.mkdir(parents=True, exist_ok=False)
    projection = read(outlook / 'published.json') if outlook is not None else None
    if projection is not None:
        if note_at is not None and instant(note_at) != instant(projection['note_at']):
            raise ValueError('请独立指定V2.5时钟或回放对应的V2.6版本')
        note_at = projection['note_at']
    summary = value_material(dest, note_at=note_at, outlook=projection,
                             research_at=projection['published_at'] if projection is not None else None)
    if not summary or 'financial_audit' not in summary:
        raise ValueError('未取得已登记财务审计，请指定 MT1_TRACKING_SCOPE')
    audit = summary['financial_audit']
    if 'error' in audit:
        raise ValueError(audit['error'])
    if 'note_error' in audit:
        raise ValueError(audit['note_error'])
    study = audit.get('note_audit', audit)
    source = ROOT / 'forward' / audit['scope_epoch'] / study['asof']
    ready = read(source / 'receipt.json')['registered']
    status = read(source / 'coverage.json')['status']
    observed, lines = {}, []
    if projection is not None:
        if projection['epoch'] != audit['scope_epoch'] or projection['day'] != study['asof']:
            raise ValueError('V2.6与回放分母不同')
        lines.append(projection['text'])
    for cut, stamp, filename in [('before', 'frozen_at', 'company-packs-frozen.json'),
                                 ('after', 'at', 'company-packs.json')]:
        packs, observed[cut] = [], {}
        at = datetime.fromisoformat(study[stamp])
        if cut == 'after' and projection is not None:
            at = datetime.fromisoformat(projection['published_at'])
        for code in codes:
            item = dict(code=code, selection=dict(cohort=str(source), status=status.get(code, 'outside')))
            pack = company_pack(ROOT, ready, item, research_at=at, outlook=projection)
            if 'financial_error' in pack:
                raise ValueError(pack['financial_error'])
            if 'note_error' in pack:
                raise ValueError(pack['note_error'])
            packs.append(pack)
            facts = pack['financial_facts']
            h, b = facts['history'], facts['bridge']
            observed[cut][code] = dict(sources=len(facts['sources']), flags=facts['flags'],
                                       fcff=h and h['fcff'], net_debt=b and b['net_debt'])
            if 'note_research' in pack:
                observed[cut][code]['note_research'] = pack['note_research']
            if 'outlook_research' in pack:
                observed[cut][code]['outlook'] = pack['outlook_research']['version']
            if 'recheck_research' in pack:
                observed[cut][code]['recheck'] = pack['recheck_research']['version']
            for key in ('condition', 'capital', 'observation'):
                if key + '_research' in pack:
                    observed[cut][code][key] = pack[key + '_research']['version']
            if cut == 'after':
                lines.append(f"**{code}｜{item['selection']['status']}** " + company_line(pack))
        atomic_json(dest / filename, packs)
    section, empty = dest / 'companies.md', dest / 'empty.md'
    section.write_text('\n\n'.join(lines))
    empty.write_text('')
    report = report_sections(empty, empty, section, tracking=summary)
    (dest / 'original-report.md').write_text(report)
    receipt = dict(source=str(source), audit=audit['path'], at=study['at'], frozen_at=study['frozen_at'],
                   not_published=True, observed=observed,
                   readers=['value_shadow.company_pack', 'action_integration.value_material',
                            'action_report.report_sections'], companies=codes,
                   pool=audit['pool'], hits=audit['hits'], empty_sections=['first', 'second'])
    if 'note_audit' in audit:
        receipt.update(note_audit=study, financial_audit_at=audit['at'], financial_asof=audit['asof'])
    if projection is not None:
        receipt.update(outlook_at=projection['published_at'], outlook=str(outlook), outlook_codes=projection['codes'])
    if 'recheck' in audit:
        receipt.update(recheck_codes=[c for c, row in observed['after'].items() if 'recheck' in row],
                       recheck_version=audit['recheck']['version'])
    atomic_json(dest / 'receipt.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path)
    parser.add_argument('codes', nargs='+')
    parser.add_argument('--outlook', type=Path, help='显式读取独立V2.6研究版本目录')
    parser.add_argument('--note-at', help='按已发布的 V2.5 补证截点回放')
    print(json.dumps(replay(**vars(parser.parse_args())), ensure_ascii=False))
