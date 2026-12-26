"""只读的逐股可算性；原值按 sources 下标、表、期、公告及字段定位。金额均为元。"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

# 对应 V2.3 原件列序。EBIT 不用供应商 ebit，折旧不与 EBITDA 相减法叠加。
EBIT = (
    "operate_profit",
    "fin_exp_int_exp",
    "fin_exp_int_inc",
    "oth_income",
    "invest_income",
    "fv_value_chg_gain",
    "asset_disp_income",
)
TAX = ("total_profit", "income_tax")
DA = ("depr_fa_coga_dpba", "use_right_asset_dep", "amort_intang_assets", "lt_amort_deferred_exp")
CAPEX = "c_pay_acq_const_fiolta"
WC = (
    "accounts_receiv",
    "notes_receiv",
    "receiv_financing",
    "contract_assets",
    "prepayment",
    "inventories",
    "acct_payable",
    "notes_payable",
    "contract_liab",
    "payroll_payable",
)
DEBT = ("st_borr", "lt_borr", "bond_payable", "non_cur_liab_due_1y", "lease_liab")
NONOP = ("trad_asset", "lt_eqt_invest", "oth_eq_invest")
FLOWS = (*EBIT, *TAX, *DA, CAPEX, "n_cashflow_act", "revenue", "n_income_attr_p", "minority_gain")
COLUMNS = {
    "income": (*EBIT, *TAX, "revenue", "n_income_attr_p", "minority_gain", "basic_eps", "diluted_eps"),
    "cashflow": (*DA, CAPEX, "n_cashflow_act", "c_cash_equ_end_period"),
    "balancesheet": (
        *WC,
        *DEBT,
        *NONOP,
        "accounts_receiv_bill",
        "accounts_pay",
        "st_bonds_payable",
        "use_right_assets",
        "money_cap",
        "minority_int",
        "total_share",
        "treasury_share",
    ),
}
PREVIOUS = {"0630": "0331", "0930": "0630", "1231": "0930"}


def _merge(rows, keys):
    """同一实际披露日只合并互补列；异值保留原值与来源，不按本地抓取顺序强取。"""
    values, absent, nulls, conflicts = {}, [], [], {}
    origins = defaultdict(list)
    for key in keys:
        available = [(i, r[key]) for i, r in rows if key in r]
        if not available:
            absent.append(key)
            continue
        seen = {}
        for i, value in available:
            if value is not None:
                seen.setdefault(value, i)
        if len(seen) > 1:
            conflicts[key] = [
                dict(value=r[key], origin=i, update_flag=r.get("update_flag"))
                for i, r in rows
                if r.get(key) is not None
            ]
        elif seen:
            value, i = next(iter(seen.items()))
            origins[str(i)].append(key)
            values[key] = value
        else:
            origins[str(available[0][0])].append(key)
            nulls.append(key)
    return dict(values=values, missing=absent, nulls=nulls, conflicts=conflicts, origins=dict(origins))


def _statement(api, versions, sources):
    latest = max(ann for ann, _, _ in versions)
    rows = [(i, r) for ann, i, r in versions if ann == latest]
    merged = _merge(rows, COLUMNS[api])
    versions = [
        dict(
            origin=i,
            ann_date=r.get("ann_date"),
            f_ann_date=r.get("f_ann_date"),
            update_flag=r.get("update_flag"),
            report_type=r["report_type"],
            comp_type=r.get("comp_type"),
        )
        for _, i, r in versions
    ]
    return dict(
        merged,
        versions=versions,
        actual=latest,
        basis="时点" if api == "balancesheet" else "年初累计",
        full=not merged["missing"]
        and any(sources[i]["full_fields"] and not sources[i]["has_more"] for i, _ in rows),
    )


def _sum(*values):
    return None if None in values else sum(values)


def _diff(a, b):
    return None if a is None or b is None else a - b


def _wc(data, conflicts):
    def pair(total, a, b):
        both = _sum(data.get(a), data.get(b))
        reported = data.get(total)
        if both is None:
            return reported
        if reported is not None and abs(both - reported) > 0.005:
            conflicts.append(total)
            return None
        return both

    assets = _sum(pair("accounts_receiv_bill", *WC[:2]), *(data.get(k) for k in WC[2:6]))
    liabilities = _sum(pair("accounts_pay", *WC[6:8]), *(data.get(k) for k in WC[8:]))
    return _diff(assets, liabilities)


def _derive(periods, financial):
    for end, p in periods.items():
        data = {k: v for table in p["tables"].values() for k, v in table["values"].items()}
        p["ytd"] = {k: data[k] for k in FLOWS if k in data}
        md = end[4:]
        # 缺相邻累计数就不推单季。EPS、股数、现金余额及其他存量永不相减。
        if md == "0331":
            p["quarter"] = dict(p["ytd"])
        elif md in PREVIOUS:
            prev = periods.get(end[:4] + PREVIOUS[md], {}).get("ytd", {})
            p["quarter"] = {k: v - prev[k] for k, v in p["ytd"].items() if k in prev}
        p["aggregates_conflict"] = []
        if financial:
            continue
        ebit = _diff(_sum(*(data.get(k) for k in EBIT[:2])), _sum(*(data.get(k) for k in EBIT[2:])))
        profit, tax = (data.get(k) for k in TAX)
        rate = tax / profit if profit and profit > 0 and tax is not None else None
        close = _wc(data, p["aggregates_conflict"])
        opening = str(int(end[:4]) - 1) + "1231"
        start = periods.get(opening, {}).get("wc_unadjusted")
        cash = data.get("c_cash_equ_end_period")
        debt = _sum(*(data.get(k) for k in DEBT))
        p.update(
            adjusted_ebit=ebit,
            tax_rate=rate,
            nopat=ebit * (1 - rate) if ebit is not None and rate is not None else None,
            da=_sum(*(data.get(k) for k in DA)),
            capex=data.get(CAPEX),
            opening=opening,
            opening_wc_unadjusted=start,
            wc_unadjusted=close,
            delta_wc_unadjusted=_diff(close, start),
            debt_v23=debt,
            net_debt_before_reserve=_diff(debt, cash),
            cash_difference_not_restriction=_diff(data.get("money_cap"), cash),
            nonop_v23=_sum(*(data.get(k) for k in NONOP)),
            cfo_less_capex=_diff(data.get("n_cashflow_act"), data.get(CAPEX)),
        )


def _dividends(events, cutoff):
    output = []
    for key, rows in sorted(events.items()):
        stage, day, end = key
        fields = (
            "cash_div_tax",
            "cash_div",
            "stk_div",
            "stk_bo_rate",
            "stk_co_rate",
            "record_date",
            "ex_date",
            "pay_date",
            "div_listdate",
            "base_date",
            "base_share",
        )
        event = _merge(rows, fields)
        raw = event["values"]
        pay, cash = raw.get("pay_date"), raw.get("cash_div_tax")
        implemented = stage == "实施" and any(r.get("imp_ann_date") for _, r in rows)
        # 送转按原基数记录，不能作增发稀释或与总股本重复相加。
        output.append(
            dict(
                event,
                end_date=end,
                div_proc=stage,
                disclosure=day,
                announcements=[
                    dict(origin=i, ann_date=r.get("ann_date"), imp_ann_date=r.get("imp_ann_date"))
                    for i, r in rows
                ],
                implemented=implemented,
                payment_due=bool(implemented and pay and pay <= cutoff and cash is not None and cash > 0),
            )
        )
    return output


def _compare(note, periods):
    """附注与接口逐字段对照；不同非空数值并列，实际核过的原件独立留存。"""
    raw = note["raw"]
    period = note["period"]
    start = str(int(period[:4]) - 1) + "1231"
    diffs = []
    for end, api, keys, values in (
        (period, "income", EBIT + TAX, raw["h1"][:9]),
        (
            period,
            "cashflow",
            (CAPEX, *DA, "c_cash_equ_end_period"),
            [raw["h1"][9], *raw["da"][:4], raw["assets"][1]],
        ),
        (start, "balancesheet", WC, raw["opening"][:7] + raw["opening"][8:]),
        (period, "balancesheet", WC, raw["june"][:7] + raw["june"][8:]),
        (period, "balancesheet", ("money_cap", *NONOP), [raw["assets"][0], *raw["assets"][2:]]),
        (period, "balancesheet", (*DEBT, "minority_int"), raw["claims"]),
        (period, "balancesheet", ("total_share",), (note["capital"]["shares"],)),
    ):
        sheet = periods.get(end, {}).get("tables", {}).get(api, {}).get("values", {})
        for k, x in zip(keys, values, strict=True):
            y = sheet.get(k)
            if x is not None and y is not None and abs(x - y) > 0.005:
                diffs.append(dict(period=end, api=api, field=k, note=x, provider=y))
    return diffs


def _visible_notes(notes, cutoff, clock):
    # 同期更正替代旧底稿，不从旧版拼回更新版未列的明细。
    visible = {}
    for n in sorted(
        notes, key=lambda x: (x["period"], x["ann_date"], datetime.fromisoformat(x["first_seen_at"]))
    ):
        if n["ann_date"] >= cutoff or datetime.fromisoformat(n["first_seen_at"]) > clock:
            continue
        result = dict(n)
        for field, date_key in (("paid_dividends", "pay_date"), ("capital_events", "ann_date")):
            if field in n:
                result[field] = [
                    r
                    for r in n[field]
                    if datetime.fromisoformat(r["first_seen_at"]) <= clock
                    and r["ann_date"] < cutoff
                    and r[date_key] <= cutoff
                ]
        visible[n["period"]] = result
    return list(visible.values())


def collection_status(observations):
    """按首见顺序消费可见记录，完整响应只关闭同一接口与请求对象此前的失败。"""
    history, active, pending = [], defaultdict(list), {}
    for key, page in observations:
        seen = page["fetched_at"]
        task = (page["api"], key)
        if page.get("error"):
            failure = dict(api=task[0], key=key, path=page["path"], failed_at=seen,
                           error=page["error"], recovered_at=None)
            history.append(failure)
            active[task].append(failure)
        if page.get("page_more", page["has_more"]):
            pending[task] = dict(api=task[0], key=key, path=page["path"], at=seen)
        elif not page.get("error"):
            pending.pop(task, None)
            if not page.get("missing_fields") and page.get("full_fields", True):
                for failure in active.pop(task, ()):
                    failure["recovered_at"] = seen
                    failure["recovered_path"] = page["path"]
    return dict(failed=[items[-1] for items in active.values()], paginated=list(pending.values()), history=history)


def build(code, industry, asof, at, pages, notes, drivers, forecasts, forward=False):
    """drivers / forecasts 由原登记入口按同一时钟选出。仅使用首见不晚于 at 的版本。"""
    clock = datetime.fromisoformat(at)
    cutoff = asof.replace("-", "")
    sources, gaps, same_day, requests = [], [], [], []
    filings, events, current = defaultdict(list), defaultdict(list), {}
    financial = industry in ("银行", "非银金融", "证券", "保险", "多元金融")
    for page in sorted(pages, key=lambda p: datetime.fromisoformat(p["fetched_at"])):
        if datetime.fromisoformat(page["fetched_at"]) > clock:
            break
        api, i = page["api"], len(sources)
        src = dict(
            api=api,
            source=page["path"],
            first_seen_at=page["fetched_at"],
            request_id=page.get("request_id"),
            missing_fields=page.get("missing_fields", []),
            has_more=page["has_more"],
            full_fields=page.get("full_fields", False),
        )
        sources.append(src)
        # 全市截面及实施日查询是独立任务，不能覆盖同接口的逐股状态。
        if api != "daily_basic" and not page.get("params", {}).get("imp_ann_date"):
            requests.append((code, page))
            if not page.get("error"):
                current[api] = src
        if page.get("error"):
            src["error"] = page["error"]
            continue
        if not page["rows"]:
            gaps.append(api + " 无记录")
        for row in page["rows"]:
            if api == "daily_basic":
                if row["trade_date"] == cutoff:
                    same_day.append((i, row))
            elif api == "dividend":
                day = row.get("imp_ann_date") or row.get("ann_date")
                if day and day < cutoff:
                    events[row["div_proc"], day, row["end_date"]].append((i, row))
            elif api in COLUMNS:
                if str(row["report_type"]) != "1":
                    src.setdefault("excluded_report_types", []).append(row["report_type"])
                    continue
                actual = row.get("f_ann_date") or row.get("ann_date")
                end = row.get("end_date")
                if not actual or not end or end > actual:
                    gaps.append(api + " 公告或报告期缺失/异常")
                elif actual < cutoff:
                    filings[end, api].append((actual, i, row))
                    if str(row.get("comp_type")) in ("2", "3", "4", "7"):
                        financial = True

    collection = collection_status(requests)
    gaps.extend(item["api"] + "：" + item["error"] for item in collection["failed"])
    gaps.extend(item["api"] + " 分页未完" for item in collection["paginated"])
    for api, src in current.items():
        if src["missing_fields"]:
            gaps.append(f"{api} 缺 {len(src['missing_fields'])} 列，见来源")
    periods = {}
    for (end, api), rows in sorted(filings.items()):
        p = periods.setdefault(end, dict(period=end, tables={}))
        p["tables"][api] = _statement(api, rows, sources)
    _derive(periods, financial)
    common = [p for p in periods.values() if len(p["tables"]) == 3]
    period = common[-1]["period"] if common else None
    if not common:
        gaps.append("缺同报告期合并三表")
    elif not all(t["full"] for t in common[-1]["tables"].values()):
        gaps.append("合并三表列或分页未齐")
    normalized = any(
        p["ytd"].get("operate_profit") is not None
        and p["ytd"].get(DA[0]) is not None
        and p["ytd"].get(CAPEX) is not None
        and p["tables"]["balancesheet"]["values"].get("money_cap") is not None
        for p in common
    )
    shares_row = _merge(same_day, ("total_share",))
    total = shares_row["values"].get("total_share")
    shares = float(Decimal(str(total)) * 10000) if total is not None else None
    dividends = _dividends(events, cutoff)
    dividend = any(d["payment_due"] for d in dividends)
    if shares is None:
        gaps.append("缺当日直接总股本")

    notes = _visible_notes(notes, cutoff, clock)
    history, bridge, discrepancies, confirmed = None, None, [], []
    for note in notes:
        end = note["period"]
        sources.append(dict(api="notes", source=note["source"], first_seen_at=note["first_seen_at"]))
        confirmed.extend(note.get("paid_dividends", []))
        for event in note.get("capital_events", []):
            if event["first_seen_at"] != note["first_seen_at"] or event["source"] != note["source"]:
                sources.append(
                    dict(api=event["kind"], source=event["source"], first_seen_at=event["first_seen_at"])
                )
            if event["kind"] == "dividend_schedule":
                dividend |= event["scheduled_pay_date"] <= cutoff and event["cash_div_tax"] > 0
        discrepancies.extend(_compare(note, periods))
        if any(t["actual"] > note["ann_date"] for t in periods.get(end, {}).get("tables", {}).values()):
            gaps.append(end + " 附注之后有新披露，待重核")
            continue
        if not financial:
            if note.get("history"):
                history = dict(note["history"], period=end)
            if note.get("bridge"):
                bridge = dict(note["bridge"], period=end)

    # 实施公告的日期是约定，不是付款证明。原件明确已派的另列，并核对同日接口口径。
    dividend |= bool(confirmed)
    if not dividend:
        gaps.append("无实施且约定已到期的现金派息记录")
    for paid in confirmed:
        for event in dividends:
            raw = event["values"]
            if (
                event["implemented"]
                and raw.get("pay_date") == paid["pay_date"]
                and raw.get("cash_div_tax") is not None
                and raw["cash_div_tax"] != paid["cash_div_tax"]
            ):
                discrepancies.append(
                    dict(
                        pay_date=paid["pay_date"],
                        api="dividend",
                        field="cash_div_tax",
                        note=paid["cash_div_tax"],
                        provider=raw["cash_div_tax"],
                    )
                )
    conflicts = bool(
        discrepancies
        or shares_row["conflicts"]
        or any(d["conflicts"] for d in dividends)
        or any(
            p["aggregates_conflict"] or any(t["conflicts"] for t in p["tables"].values())
            for p in periods.values()
        )
    )
    if conflicts:
        gaps.append("存在数值冲突，详见分表、附注对照或股本派息记录")
    proxy = common[-1].get("cfo_less_capex") if common else None
    adjusted_ebit = bool(history) or any(p.get("adjusted_ebit") is not None for p in common)
    da = bool(history) or any(p.get("da") is not None for p in common)
    has_forecast = any(r["nprofit"] is not None or r["eps"] is not None for r in forecasts)
    if financial:
        gaps.append("金融类：一般工商业经营营运资本、净债和FCFF不适用")
    else:
        if not adjusted_ebit:
            gaps.append("缺完整营业利润调整项")
        if not da:
            gaps.append("缺四项折旧摊销（含使用权）")
        if not history:
            gaps.append("缺使用权新增及配对工程设备应付附注，CFO减购建不作FCFF")
        if not bridge:
            gaps.append("缺计息债、租赁到期、现金限制与经营留存、非经营资产或少数权益核对")
        if not drivers:
            gaps.append("无已登记经营驱动")
        if not has_forecast:
            gaps.append("无可见盈利预测")
        if not forward:
            gaps.append("未登记公司专属再投资、折现与稳态路径")
    flags = dict(
        statements=bool(common),
        full=bool(common) and all(t["full"] for t in common[-1]["tables"].values()),
        normalized=normalized,
        adjusted_ebit=adjusted_ebit,
        da=da,
        delta_wc=bool(history),
        notes=bool(notes),
        bridge=bool(bridge),
        dividend=dividend,
        payment_confirmed=bool(confirmed),
        shares=shares is not None,
        fcff_inputs=bool(history),
        proxy=proxy is not None and not history,
        drivers=bool(drivers),
        forecasts=has_forecast,
        forward=bool(forward and history and bridge),
        financial=financial,
        conflict=conflicts,
        paginated=bool(collection["paginated"]),
        failed=bool(collection["failed"]),
    )
    return dict(
        code=code,
        industry=industry,
        asof=asof,
        research_at=at,
        flags=flags,
        collection=collection,
        gaps=list(dict.fromkeys(gaps)),
        sources=sources,
        period=period,
        periods=list(periods.values()),
        notes=notes,
        discrepancies=discrepancies,
        history=history,
        bridge=bridge,
        proxy=proxy,
        shares=shares,
        daily_basic=shares_row,
        dividends=dividends,
        confirmed_payments=confirmed,
        drivers=drivers,
        forecasts=forecasts,
        units=dict(
            currency="CNY",
            amounts="元",
            scope="合并",
            shares="股",
            daily_basic="万股",
            base_share="万股",
            treasury_share="元非股",
            eps="元/股",
            dps="元/股",
            rates="小数",
        ),
    )
