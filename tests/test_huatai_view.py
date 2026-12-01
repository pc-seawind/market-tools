import os
from pathlib import Path
import subprocess

import pytest

from mt1 import huatai_daily as raw, huatai_view as view
from scripts.prepare_investment_cron import REPORTS, wire_brief


STOCKS = [
    {'code': '001309.SZ', 'name': '甲公司', 'market': 'CN'},
    {'code': '601138.SH', 'name': '乙公司', 'market': 'CN'},
    {'code': '00992.HK', 'name': '丙公司', 'market': 'HK'},
]


def consultation(root, day, uk_hour='10', failed=()):
    base = root / (day + '-' + uk_hour)
    scope = root / 'scope.json'
    raw.save(scope, {'confirmed_holdings': STOCKS})
    raw.prepare(base, 'evening', scope, f'{day}T{uk_hour}:30:00+00:00')

    def answer(q):
        result = (raw.error('这次未成功') if any(code in q for code in failed) else
                  {'ok': True, 'data': {'answer': '供应商重复全文不应发布' * 6000}})
        import json
        return result, json.dumps(result)

    raw.collect(base, answer)
    return base


def test_comparison_skips_same_day_and_retains_real_previous(tmp_path):
    registry = tmp_path / 'index/latest.json'
    old = consultation(tmp_path, '2026-11-30')
    now = consultation(tmp_path, '2026-12-01', failed=('00992.HK',))
    later = consultation(tmp_path, '2026-12-01', uk_hour='11')
    assert view.comparison(old,registry)['previous'] is None
    ctx = view.comparison(now,registry)
    assert view.comparison(now,registry) == ctx
    assert ctx['previous']['date'] == '2026-11-30'
    assert ctx['stocks'][2]['today'] is None
    assert view.comparison(later,registry)['previous']['archive'] == str(old)
    assert raw.read(registry)['latest']['archive'] == str(later)
    assert view.comparison(now,registry)['previous']['archive'] == str(old)
    assert raw.read(registry)['latest']['archive'] == str(later)


def test_evening_view_ships_natural_summary_and_delta_without_second_api(tmp_path):
    registry = tmp_path / 'idx.json'
    prior = consultation(tmp_path, '2026-11-30')
    view.comparison(prior,registry)
    base = consultation(tmp_path, '2026-12-01', failed=('00992.HK',))
    ctx = view.comparison(base,registry)
    c = tmp_path / 'consumer'; c.mkdir()
    raw.save(c/'huatai-comparison.json',ctx)
    raw.save(c/'daily.md','本方结论保留\n')
    raw.save(c/'consumer-receipt.json',{'report':{'out':str(c/'daily.md')}})
    notes = {STOCKS[0]['code']:{'comparison':'unchanged','analysis':'仍偏震荡，核心驱动没有变。'},
             STOCKS[1]['code']:{'comparison':'changed','analysis':'由偏强改为震荡。订单预期放慢，关注交付是否恢复。'}}
    p = tmp_path/'notes.json';raw.save(p,notes)
    script = Path(__file__).resolve().parents[1]/'docs/mt13/deployment/report-consumers.sh'
    out = tmp_path/'out'
    run = subprocess.run(['bash',str(script),'evening-view',str(c),str(p),str(out)],
                         env={**os.environ,'PYTHONSAFEPATH':'1'}, cwd=tmp_path,
                         capture_output=True,text=True,timeout=10)
    assert run.returncode == 0, run.stderr
    pub = raw.read(out/'publication-parts.json')
    assert len(pub['parts']) == 1
    md = Path(pub['parts'][0]['path']).read_text()
    assert '本方结论保留' in md and '维持 2026-11-30 晚间判断' in md and '由偏强改为震荡' in md
    assert '本轮未取得华泰分析：丙公司' in md and '供应商重复全文' not in md
    assert '供应商重复全文' in raw.read(base/'001309.SZ/result.json')['answer']
    assert raw.read(base/'001309.SZ/result.json')['attempts'][0]['attempt'] == 1


def test_first_day_can_publish_current_judgment_but_cannot_claim_it_is_unchanged(tmp_path):
    ctx = view.comparison(consultation(tmp_path,'2026-12-01'),tmp_path/'idx.json')
    notes = {s['code']:{'comparison':'unchanged','analysis':'观点一样'} for s in STOCKS}
    with pytest.raises(ValueError,match='没有前一份有效分析'):
        view.markdown(ctx,notes)
    assert '未作前日比较' in view.markdown(ctx,{c:{**n,'comparison':'uncompared'} for c,n in notes.items()})


def test_prompt_phase_boundaries():
    for name,phase in REPORTS.items():
        body = wire_brief(name,'original')
        assert body == wire_brief(name,body)
        assert '正文与群摘要不贴技术/TA JSON' in body
        assert ('每股一行' in body) == (phase == 'morning')
        assert ('evening-view' in body) == (phase == 'evening')
        assert body.endswith('original')
    assert wire_brief('narrative-radar-daily','other') == 'other'
