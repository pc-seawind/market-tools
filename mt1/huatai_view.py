"""Compare registered evening consultations and publish only the useful delta."""
import argparse
from datetime import datetime
import fcntl
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .data import HERE
from .huatai_daily import publication_parts, read, save

REGISTRY = HERE / '.cron_state/huatai-evening/latest.json'
BJ = ZoneInfo('Asia/Shanghai')


def entry(base, manifest):
    return {'archive': str(base), 'run_id': manifest['run_id'], 'asof': manifest['asof'],
            'date': datetime.fromisoformat(manifest['asof']).astimezone(BJ).date().isoformat()}


def prior_entry(path, current, complete):
    # Keep the previous date even when the same day's report is recomposed.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            saved = read(path)
        except FileNotFoundError:
            saved = {'latest': None, 'previous': None}
        latest = saved['latest']
        prior = next((r for r in (latest, saved['previous'])
                      if r and r['date'] < current['date']), None)
        if complete and (not latest or datetime.fromisoformat(current['asof']) > datetime.fromisoformat(latest['asof'])):
            save(path, {'latest': current, 'previous': prior})
    return prior


def comparison(base, registry=None):
    base = Path(base).resolve()
    manifest = read(base / 'manifest.json')
    if manifest['phase'] != 'evening':
        raise ValueError('comparison requires evening consultation')
    current = entry(base, manifest)
    try:
        rows = read(base / 'complete.json')['results']
        completed = True
    except FileNotFoundError:
        rows = []
        for stock in manifest['stocks']:
            try:
                rows.append(read(base / stock['code'] / 'result.json'))
            except FileNotFoundError:
                continue
        completed = False
    prior = prior_entry(Path(registry or REGISTRY), current, completed)
    # Use the registered prior date, never yesterday's cached answer as today's.
    previous_ok = set()
    if prior:
        previous_ok = {r['stock']['code'] for r in read(Path(prior['archive']) / 'complete.json')['results'] if r['ok']}
    current_ok = {r['stock']['code'] for r in rows if r['ok']}
    return {'current': current, 'previous': prior, 'complete': completed, 'stocks': [
        {**s, 'today': str(base / s['code'] / 'result.json') if s['code'] in current_ok else None,
         'prior': str(Path(prior['archive']) / s['code'] / 'result.json') if s['code'] in previous_ok else None}
        for s in manifest['stocks']]}


def markdown(context, notes):
    stocks = context['stocks']
    if set(notes) != {s['code'] for s in stocks if s['today']}:
        raise ValueError('华泰摘要须覆盖本轮实际返回的标的，不得给失败项编造结论')
    lines = ['**华泰晚盘观点**']
    for s in stocks:
        if not s['today']:
            continue
        item = notes[s['code']]
        mode, analysis = item['comparison'], item['analysis'].strip()
        if not analysis or mode not in ('unchanged', 'changed', 'uncompared'):
            raise ValueError('华泰摘要缺少比较结论或分析：' + s['code'])
        if mode != 'uncompared' and not s['prior']:
            raise ValueError('没有前一份有效分析，不能声称华泰判断变化或维持：' + s['code'])
        if mode == 'unchanged':
            if len(analysis) > 160 or '\n' in analysis:
                raise ValueError('华泰结论未变时，只保留一两句简析：' + s['code'])
            status = f"维持 {context['previous']['date']} 晚间判断"
        elif mode == 'changed':
            status = '判断有变'
        else:
            status = '本轮观点（未作前日比较）'
        lines.append(f"- **{s['name']}｜{status}**：{analysis}")
    failed = [s['name'] for s in stocks if not s['today']]
    if failed:
        lines.append('本轮未取得华泰分析：' + '、'.join(failed) + '。')
    return '\n'.join(lines) + '\n'


def publish(consumer, notes_path, out):
    consumer, out = Path(consumer), Path(out)
    context = read(consumer / 'huatai-comparison.json')
    notes = read(Path(notes_path))
    briefing = markdown(context, notes)
    receipt = read(consumer / 'consumer-receipt.json')
    base = receipt['report']['out'] if 'report' in receipt else receipt['fallback']['path']
    out.mkdir(parents=True, exist_ok=False)
    target = out / 'daily.md'
    save(target, Path(base).read_text().rstrip() + '\n\n' + briefing)
    result = publication_parts(target, out)
    save(out / 'huatai-view-receipt.json', {'source': context['current'], 'prior': context['previous'],
         'comparisons': {code: row['comparison'] for code, row in notes.items()}})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('register').add_argument('--base', required=True)
    render = sub.add_parser('publish')
    for arg in ('consumer', 'input', 'out'):
        render.add_argument('--' + arg, required=True)
    a = p.parse_args()
    if a.action == 'register':
        result = comparison(a.base)
    else:
        result = publish(a.consumer, a.input, a.out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
