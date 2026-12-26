"""不接网络或生产登记；用定值分解及固定原件复算边界。"""

from pytest import approx

from mt1 import value_financial_facts as f
from mt1.value_note_cases import H, notes_for

AT = "2026-12-26T23:00:00+08:00"
THEN = "2026-12-25T16:00:00+08:00"
END = "20260630"


def page(api, rows, seen=THEN, **kwargs):
    return (
        dict(api=api, rows=rows, fetched_at=seen, path=api + seen, has_more=False, full_fields=False)
        | kwargs
    )


def row(end=END, actual="20260820", **kwargs):
    return dict(report_type="1", end_date=end, f_ann_date=actual, ann_date="20260819") | kwargs


def get(*pages, at=AT, industry="医药生物", notes=(), forecasts=(), forward=False):
    return f.build(H, industry, "2026-12-25", at, pages, notes, [], forecasts, forward)


def statements():
    income = row(
        operate_profit=100,
        fin_exp_int_exp=10,
        fin_exp_int_inc=2,
        oth_income=5,
        invest_income=3,
        fv_value_chg_gain=1,
        asset_disp_income=-1,
        income_tax=20,
        total_profit=80,
        revenue=220,
        n_income_attr_p=45,
        minority_gain=15,
        diluted_eps=0.2,
        basic_eps=0.3,
    )
    cash = row(
        depr_fa_coga_dpba=3,
        use_right_asset_dep=1,
        amort_intang_assets=2,
        lt_amort_deferred_exp=0,
        n_cashflow_act=50,
        c_cash_equ_end_period=40,
        c_pay_acq_const_fiolta=100,
    )
    balance = row(
        accounts_receiv=60,
        notes_receiv=10,
        accounts_receiv_bill=70,
        inventories=80,
        acct_payable=30,
        notes_payable=5,
        accounts_pay=35,
        receiv_financing=5,
        prepayment=5,
        contract_assets=10,
        contract_liab=8,
        payroll_payable=7,
        st_borr=1,
        lt_borr=2,
        bond_payable=3,
        non_cur_liab_due_1y=4,
        lease_liab=5,
        use_right_assets=12,
        st_bonds_payable=0,
        minority_int=11,
        money_cap=50,
        trad_asset=6,
        lt_eqt_invest=1,
        oth_eq_invest=1,
        total_share=2000,
        treasury_share=400,
    )
    opening = dict(balance, end_date="20251231", inventories=50, f_ann_date="20260331")
    return (
        page("income", [income], full_fields=True),
        page("cashflow", [cash], full_fields=True),
        page("balancesheet", [balance, opening], full_fields=True),
    )


def test_v23_components_not_fcff_without_lease_additions_and_trade_payable_notes():
    facts = get(*statements())
    assert facts["flags"]["full"] and facts["flags"]["normalized"]
    p = facts["periods"][-1]
    assert (p["adjusted_ebit"], p["tax_rate"], p["nopat"]) == (100, 0.25, 75)
    assert p["da"] == 6 and p["capex"] == 100
    assert p["opening"] == "20251231"
    assert (p["opening_wc_unadjusted"], p["wc_unadjusted"], p["delta_wc_unadjusted"]) == (90, 120, 30)
    assert p["debt_v23"] == 15 and p["net_debt_before_reserve"] == -25
    assert p["cash_difference_not_restriction"] == 10 and p["nonop_v23"] == 8
    assert facts["proxy"] == -50 and facts["flags"]["proxy"]
    assert not facts["flags"]["fcff_inputs"] and not facts["flags"]["delta_wc"]
    assert facts["shares"] is facts["history"] is facts["bridge"] is None


def test_column_append_preserves_first_seen_and_genuine_zero():
    old = page("cashflow", [row(n_cashflow_act=0, c_pay_acq_const_fiolta=20)])
    new = page("cashflow", [row(depr_fa_coga_dpba=5, use_right_asset_dep=None)], seen=AT)
    assert "depr_fa_coga_dpba" in get(new, old, at=THEN)["periods"][0]["tables"]["cashflow"]["missing"]
    facts = get(new, old)
    sheet = facts["periods"][0]["tables"]["cashflow"]
    assert set(sheet["origins"]["0"]) == {"n_cashflow_act", f.CAPEX}
    assert facts["sources"][0]["first_seen_at"] == THEN
    assert sheet["values"]["n_cashflow_act"] == 0 and facts["periods"][0]["cfo_less_capex"] == -20
    assert sheet["nulls"] == ["use_right_asset_dep"]
    assert "amort_intang_assets" in sheet["missing"] and not sheet["full"]


def test_prior_actual_disclosure_and_same_announcement_conflict():
    old = page("income", [row(revenue=1, basic_eps=3)])
    changed = page(
        "income", [row(actual="20261012", revenue=2), row(actual="20261225", revenue=99)], seen=AT
    )
    assert get(old, changed, at=THEN)["periods"][0]["ytd"]["revenue"] == 1
    sheet = get(old, changed)["periods"][0]["tables"]["income"]
    assert sheet["actual"] == "20261012" and sheet["values"] == {"revenue": 2}
    assert "basic_eps" in sheet["missing"] and len(sheet["versions"]) == 2
    conflicting = page("income", [row(actual="20261012", revenue=3)], seen=AT)
    facts = get(old, changed, conflicting)
    assert facts["flags"]["conflict"]
    assert "revenue" not in facts["periods"][0]["ytd"]
    diff = facts["periods"][0]["tables"]["income"]["conflicts"]
    assert [x["value"] for x in diff["revenue"]] == [2, 3]


def test_ytd_differences_never_use_parent_stocks_or_nonadjacent_quarters():
    rows = [
        row("20251231", revenue=900),
        row("20260331", revenue=100, diluted_eps=0.1),
        row(revenue=230, diluted_eps=0.2),
        row(report_type="6", revenue=300),
        row(report_type="2", revenue=400),
        row("20260930", actual="20261031", revenue=310),
    ]
    facts = get(page("income", rows))
    fy, q1, half, nine = facts["periods"]
    assert fy["quarter"] == {}
    assert q1["quarter"] == {"revenue": 100}
    assert half["quarter"] == {"revenue": 130} and nine["quarter"] == {"revenue": 80}
    assert facts["sources"][0]["excluded_report_types"] == ["6", "2"]


def test_full_response_is_not_full_data_and_aggregate_does_not_hide_conflict():
    inc, cash, balance = statements()
    inc["rows"][0]["income_tax"] = None
    balance["rows"][0]["accounts_pay"] = 34
    cash["rows"][0]["lt_amort_deferred_exp"] = None
    facts = get(inc, cash, balance)
    p = facts["periods"][-1]
    assert facts["flags"]["full"] and not facts["flags"]["da"]
    assert facts["flags"]["conflict"] and p["aggregates_conflict"] == ["accounts_pay"]
    assert p["da"] is p["nopat"] is p["wc_unadjusted"] is p["delta_wc_unadjusted"] is None


def test_only_direct_daily_shares_and_implemented_cash_dividend_due():
    shares = page(
        "daily_basic",
        [dict(trade_date="20261224", total_share=200), dict(trade_date="20261225", total_share=12.3456)],
    )
    proposed = dict(
        end_date=END, ann_date="20260731", cash_div_tax=0.2, div_proc="预案", pay_date="20261028"
    )
    stock = dict(
        proposed, div_proc="实施", imp_ann_date="20261001", cash_div_tax=0, stk_div=0.4, stk_co_rate=0.4
    )
    future = dict(stock, end_date="20260930", cash_div_tax=0.5, pay_date="20261226")
    events = page("dividend", [proposed, stock, future, dict(future, imp_ann_date="20261225")])
    facts = get(shares, events)
    assert facts["shares"] == 123456 and len(facts["dividends"]) == 3
    assert not facts["flags"]["dividend"]
    cash = page("dividend", [dict(stock, cash_div_tax=0.2, imp_ann_date="20261211", pay_date="20261225")])
    due = get(events, cash, cash)
    assert len(due["dividends"]) == 4 and due["flags"]["dividend"]
    assert not due["flags"]["payment_confirmed"]


def test_not_applicable_pagination_and_failure_are_separate():
    inc, cash, balance = statements()
    cash["has_more"] = True
    inc["rows"][0]["comp_type"] = "2"
    issue = page("dividend", [], error="权限限制", request_id="request")
    facts = get(inc, cash, balance, issue)
    flags = facts["flags"]
    assert flags["financial"] and flags["paginated"] and flags["failed"] and not flags["full"]
    assert not flags["proxy"] and facts["proxy"] is None
    assert "dividend：权限限制" in facts["gaps"] and facts["sources"][-1]["request_id"] == "request"
    assert get(industry="非银金融")["flags"]["financial"]


def test_actual_note_clock_amendment_and_own_clocks_for_corporate_actions():
    (n,) = notes_for(H)
    paid = dict(first_seen_at=AT, ann_date="20261224", pay_date="20261224", cash_div_tax=1.2)
    event = dict(first_seen_at=AT, ann_date="20261130", kind="增发", source="发行公告")
    updated = dict(n, paid_dividends=[paid], capital_events=[event])
    assert not get(at=THEN, notes=[updated])["notes"]
    early = get(at=n["first_seen_at"], notes=[updated])
    assert early["notes"][0]["paid_dividends"] == [] and early["notes"][0]["capital_events"] == []
    assert early["history"]["fcff"] == approx(n["history"]["fcff"])
    assert not early["flags"]["forward"]
    later = get(notes=[updated], forward=True)
    assert later["flags"]["payment_confirmed"] and later["flags"]["forward"]
    assert later["notes"][0]["capital_events"] == [event]
    revision = dict(n, ann_date="20261101", first_seen_at=AT)
    assert get(notes=[revision, updated])["notes"] == [revision]
    changed = get(
        page("income", [row(operate_profit=10, actual="20261130")]), notes=[updated], forward=True
    )
    assert changed["flags"]["conflict"] and not changed["flags"]["fcff_inputs"]
    assert not changed["flags"]["bridge"] and not changed["flags"]["forward"]


def test_forecast_requires_actual_estimate_not_just_a_report():
    missing = dict(nprofit=None, eps=None)
    assert not get(forecasts=[missing])["flags"]["forecasts"]
    assert get(forecasts=[dict(missing, nprofit=0)])["flags"]["forecasts"]


def test_same_publication_two_update_flags_and_historical_supplement():
    old = page("cashflow", [row(n_cashflow_act=1)], missing_fields=["depr_fa_coga_dpba"])
    new = page(
        "cashflow",
        [
            row(update_flag="0", depr_fa_coga_dpba=123765708.62),
            row(update_flag="1", depr_fa_coga_dpba=125283322.11),
        ],
        seen=AT,
    )
    facts = get(old, new)
    diff = facts["periods"][0]["tables"]["cashflow"]["conflicts"]["depr_fa_coga_dpba"]
    assert [r["update_flag"] for r in diff] == ["0", "1"]
    assert facts["sources"][0]["missing_fields"] == ["depr_fa_coga_dpba"]
    assert not any(g.startswith("cashflow 缺") for g in facts["gaps"])


def test_payment_evidence_differs_from_only_scheduled_date():
    from mt1.value_note_cases import B, L

    beer = get(notes=notes_for(B))
    assert beer["flags"]["dividend"] and not beer["flags"]["payment_confirmed"]
    paid = notes_for(L)
    actual = get(notes=paid)
    assert actual["flags"]["payment_confirmed"] and actual["flags"]["dividend"]
    provider = page(
        "dividend",
        [
            dict(
                ann_date="20251201",
                end_date=END,
                imp_ann_date="20260115",
                div_proc="实施",
                pay_date="20260130",
                cash_div_tax=1.36,
            )
        ],
    )
    other = get(provider, notes=paid)
    assert other["flags"]["conflict"] and other["discrepancies"][0]["field"] == "cash_div_tax"
