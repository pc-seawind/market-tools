"""R2 离线验算，不在运行接口内调用。"""

from decimal import Decimal
import gzip
import json
from pathlib import Path

from test_value_v214_delivery import SLOTS, eq, independent, legacy, load, table


def scan(q):
    # 只加已列金额；不用应付利息、应付股利和财务费用明细重复加总。
    checks = {}
    for col in ("cells", "prior"):
        data = q[col]
        v = {
            r["row"]: Decimal(r["raw"].replace(",", ""))
            for r in data.values()
            if r["raw"]
        }
        assert all(
            r["value"] is None
            if not r["raw"]
            else Decimal(str(r["value"])) == v[r["row"]]
            for r in data.values()
        )
        assert data["long_payable"]["value"] is None

        def total(target, parts):
            expected = sum(
                (-1 if name.startswith("-") else 1) * v[name.lstrip("-")]
                for name in parts.split()
            )
            assert v[target] == expected, (col, target, v[target], expected)
            checks[col + "." + target] = str(expected)

        total(
            "流动资产合计",
            "货币资金 应收票据 应收账款 应收款项融资 预付款项 其他应收款 存货 合同资产 其他流动资产",
        )
        total(
            "非流动资产合计",
            "其他权益工具投资 固定资产 在建工程 使用权资产 无形资产 长期待摊费用 递延所得税资产",
        )
        total("资产总计", "流动资产合计 非流动资产合计")
        total(
            "流动负债合计",
            "短期借款 应付票据 应付账款 合同负债 应付职工薪酬 应交税费 其他应付款 一年内到期的非流动负债 其他流动负债",
        )
        total("非流动负债合计", "租赁负债 递延收益 递延所得税负债")
        total("负债合计", "流动负债合计 非流动负债合计")
        total(
            "归属于母公司所有者权益合计",
            "股本 资本公积 其他综合收益 专项储备 盈余公积 未分配利润",
        )
        total("所有者权益合计", "归属于母公司所有者权益合计 少数股东权益")
        total("负债和所有者权益总计", "负债合计 所有者权益合计")
        assert v["资产总计"] == v["负债和所有者权益总计"]
        total("营业总收入", "营业收入")
        total("营业总成本", "营业成本 税金及附加 销售费用 管理费用 研发费用 财务费用")
        total(
            "营业利润",
            "营业总收入 -营业总成本 其他收益 投资收益 信用减值损失 资产减值损失 资产处置收益",
        )
        total("利润总额", "营业利润 营业外收入 -营业外支出")
        total("净利润", "利润总额 -所得税费用")
        assert v["净利润"] == v["归属于母公司股东的净利润"] + v["少数股东损益"]
        total(
            "经营活动现金流入小计",
            "销售商品、提供劳务收到的现金 收到的税费返还 收到其他与经营活动有关的现金",
        )
        total(
            "经营活动现金流出小计",
            "购买商品、接受劳务支付的现金 支付给职工以及为职工支付的现金 支付的各项税费 支付其他与经营活动有关的现金",
        )
        total(
            "投资活动现金流入小计", "处置固定资产、无形资产和其他长期资产收回的现金净额"
        )
        total("投资活动现金流出小计", "购建固定资产、无形资产和其他长期资产支付的现金")
        total(
            "筹资活动现金流入小计",
            ("吸收投资收到的现金 " if col == "cells" else "")
            + "取得借款收到的现金 收到其他与筹资活动有关的现金",
        )
        total(
            "筹资活动现金流出小计",
            "偿还债务支付的现金 分配股利、利润或偿付利息支付的现金 支付其他与筹资活动有关的现金",
        )
        for a in ("经营", "投资", "筹资"):
            total(
                a + "活动产生的现金流量净额",
                f"{a}活动现金流入小计 -{a}活动现金流出小计",
            )
        total(
            "现金及现金等价物净增加额",
            "经营活动产生的现金流量净额 投资活动产生的现金流量净额 筹资活动产生的现金流量净额",
        )
        total(
            "期末现金及现金等价物余额",
            "期初现金及现金等价物余额 现金及现金等价物净增加额",
        )
    for k, raw in zip(
        ["revenue", "n_income_attr_p", "n_cashflow_act", "basic_eps", "diluted_eps"],
        [*q["summary"]["yuan"].values(), *q["summary"]["yuan_per_share"].values()],
    ):
        assert q["cells"][k]["raw"] == raw
    return checks


def archived(folder, key):
    with gzip.open(folder / (key + ".json.gz")) as f:
        return json.load(f)


def trial_checks(root, prior):
    report = {}
    for path in sorted((root / "model/inputs").glob("*.json")):
        t = load(path)["facts"]
        x = t["x"]
        p = load(root / "papers" / path.name)
        old = load(prior / "model/inputs" / path.name)["facts"]
        m = load(root / "model/results" / path.name)
        assert m["relative"] == load(prior / "model/results" / path.name)["relative"]
        seg = x["profile"]
        assert (
            dict(old["x"], profile=dict(old["x"]["profile"], yoy_pct=seg["yoy_pct"]))
            == x
        )
        assert old["windows"] == t["windows"]
        s = p["segment_review"]
        assert s["segment"] == seg["segment"] and s["source"]["source"].startswith(
            "https://"
        )
        pct = (
            float(s["raw"].rstrip("%"))
            if "raw" in s
            else (8353227554.14 / 8606497447.09 - 1) * 100
        )
        eq(seg["yoy_pct"], pct)
        tilt = (1 + pct / 100) * x["periods"]["20250630"]["revenue"] / x["h1_sales"]
        eq(tilt, m["driver"]["tilt"])
        share = seg["sales"] / x["h1_sales"]
        margin = 1 - seg["cost"] / seg["sales"]
        rest = (
            x["periods"]["20260630"]["grossprofit_margin"] / 100 - margin * share
        ) / (1 - share)
        op = []
        for i, r in enumerate(m["driver"]["rows"], 1):
            part = seg["sales"] * tilt ** min(i, 3)
            mix = part / (x["h1_sales"] - seg["sales"] + part)
            delta = (mix - share) * (margin - rest)
            eq(delta, r["mix_effect"])
            op.append(dict(annual=r["annual"], margin=x["ebit"] / x["sales"] + delta))
            eq(op[-1]["margin"], r["margin"])
        q = p["q3"]["cells"]

        def raw(k):
            if not q[k]["raw"]:
                assert q[k]["excluded"]
                return 0
            return float(q[k]["raw"].replace(",", ""))

        eq(x["cash"], raw("c_cash_equ_end_period"))
        eq(p["bridge"]["excluded"], raw("money_cap") - x["cash"])
        eq(x["shares"], round(p["bridge"]["market"]["raw"]["total_share"] * 10000))
        eq(x["nci"], raw("minority_int"))
        eq(
            x["nonop"],
            sum(raw(k) for k in ("trad_asset", "lt_eqt_invest", "oth_eq_invest")),
        )
        debt = sum(
            raw(k)
            for k in (
                "st_borr",
                "lt_borr",
                "bond_payable",
                "lease_liab",
                "non_cur_liab_due_1y",
            )
        )
        if q.get("long_payable", {}).get("value") is not None:
            debt += raw("long_payable")
        else:
            assert p["bridge"]["long_claim"]["excluded"]
        eq(x["debt"], debt)
        b = m["relative"]
        for k in ("peer", "history"):
            if k in b:
                eq(
                    p["relative"][k]["median"] * b["profit"] / x["shares"],
                    b[k]["value"],
                )
        checks = {}
        for period, pair in m["windows"].items():
            for freq, case in pair.items():
                special = max(
                    abs(x["ebit"] / x["sales"] - x["history"]["ebit"] / x["h1_sales"]),
                    abs(
                        x["periods"]["20260930"]["grossprofit_margin"]
                        - x["periods"]["20250930"]["grossprofit_margin"]
                    )
                    / 100,
                )
                eq(special, m["specific"])
                for tag, shock, bump in (
                    ("基档", 0, 0),
                    ("联合", 0.01, 0.01),
                    ("专项联合", special, 0.01),
                ):
                    z = case["tests"][tag]
                    key = period + freq + tag
                    if op[-1]["margin"] <= shock:
                        assert (
                            z["reason"] == "稳态利润非正"
                            and z["value"] is None
                            and "reverse" not in z
                        )
                        checks[key] = z["reason"]
                        continue
                    hand = independent(
                        x,
                        op,
                        case["capital"]["beta"],
                        p["action"]["paid"],
                        shock,
                        30 if bump else 0,
                        bump,
                    )
                    for k in ("value", "terminal_pv", "explicit", "ev"):
                        eq(hand[k], z[k])
                    inv = z["reverse"]
                    eq(inv["check"], x["price"])
                    if tag == "基档":
                        rev = case["sides"]["基"]["reverse"]
                        eq(rev["intercept"] + rev["slope"] * rev["margin"], x["price"])
                    checks[key] = dict(hand, margin=inv["margin"], check=inv["check"])
        report[path.stem] = dict(
            yoy=pct,
            tilt=tilt,
            first=m["driver"]["rows"][0]["mix_effect"],
            last_margin=op[-1]["margin"],
            shares=x["shares"],
            debt=debt,
            cash=x["cash"],
            paid=p["action"]["paid"],
            checks=checks,
        )
    assert len(report) == 8
    return report


def readers(folder, view, prior):
    receipt = load(folder / "receipt.json")
    assert receipt["not_published"] and receipt["outlook_at"] == view["published_at"]
    audit = load(folder / "value-tracking.json")["financial_audit"]
    reports = [
        (folder / name).read_text()
        for name in ("original-report.md", "value-tracking.md")
    ]
    for report in reports:
        for piece in (
            "九月账面 1111",
            "九月税后 0011",
            "4.4421<4.49",
            "4.5323>4.49",
            "11.4673",
            "9.9913",
            "7600万股",
            "九月账面 1100",
            "仅三笔权益工具税后 1000",
            "另付资助950万元",
            "6.9928",
            "非到账",
            "-1.1001个百分点",
            "3,167,203.53",
            "132,286,390.61",
            "稳态利润非正",
            "固定结构",
        ):
            assert piece in report, piece
    assert "mt1.v2.14.1" not in (folder / "company-packs-frozen.json").read_text()
    cross = table(prior / "annex/asset-cross.csv")
    totals = {}
    for pack in load(folder / "company-packs.json"):
        c = pack["code"]
        for name in ("capital", "recheck", "condition", "observation"):
            if c not in view[name]["items"]:
                assert name + "_research" not in pack
                continue
            item = pack[name + "_research"]
            assert item == audit[name]["items"][c] == view[name]["items"][c]
            assert all(item["text"] in report for report in reports)
        if c == "000856.SZ":
            q = pack["recheck_research"]["review"]["q3"]
            assert q["cells"]["long_payable"]["value"] is None
            assert "仅扫描摘要" not in pack["recheck_research"]["text"]
        cap = pack.get("capital_research", {})
        if "asset" in cap:
            assert cap["asset"] == [
                dict(r, line=i)
                for i, r in enumerate(cross, 2)
                if r["code"] == c and (r["window"], r["cost"]) in SLOTS
            ]
            for row in cap["asset_summary"]:
                seq = "".join(
                    "1" if cross[j - 2]["covers"] == "True" else "0"
                    for j in row["lines"]
                )
                assert seq == row["sequence"]
            totals[c] = len(cap["asset"])
        if c == "600630.SH":
            assert "0.9661" not in cap["text"] and "稳态利润非正" in cap["text"]
    assert totals == {"000419.SZ": 232, "600210.SH": 800}
    keys = [
        "outlook_at",
        "readers",
        "not_published",
        "recheck_version",
        "companies",
        "frozen_at",
    ]
    return dict(path=str(folder), rows=totals, **{k: receipt[k] for k in keys})


def all_assets(folder, parent):
    rows = table(folder / "asset-cross.csv")
    inputs = {
        c: load(parent / "model/inputs" / (c + ".json"))["facts"]["x"]
        for c in {r["code"] for r in rows}
    }

    def key(r):
        return r["code"], r["window"], r["cost"], r["stress"]

    free = {
        key(r): float(r["free"])
        for r in rows
        if r["origin"] == "原格" and r["recognize_cash"] == "True"
    }
    counts = {}
    for r in rows:
        x = inputs[r["code"]]
        cash = free[key(r)] - float(r["occupation"])
        if r["recognize_cash"] == "False":
            cash = min(0, cash)
        ev = float(r["ev"])
        net = float(r["net"])
        need = x["price"] * x["shares"] + x["debt"] + x["nci"] - ev - cash
        value = (ev + cash + net - x["debt"] - x["nci"]) / x["shares"]
        eq(value, float(r["value"]))
        eq(need, float(r["required_net"]))
        eq(net - need, float(r["headroom"]))
        assert (value >= x["price"]) == (r["covers"] == "True")
        if r["critical"]:
            after = max(0, need - (136522020 if "逐项" in r["asset"] else 0))
            price = (after + max(0, after - 231541202.80) / 3) / 123321299
            eq(price, float(r["critical"]))
        counts[r["origin"]] = counts.get(r["origin"], 0) + 1
    return counts


def check(root, prior, parent):
    folder = root / "annex"
    old = load(prior / "final-continuation/published.json")
    first = load(root / "published.json")
    last = load(root / "forward/reader/published.json")
    assert old["published_at"] < first["published_at"] < last["published_at"]
    assert len(old["capital"]["items"]["000419.SZ"]["asset"]) == 2
    assert "仅扫描摘要" in old["recheck"]["items"]["000856.SZ"]["text"]
    assert first["summary"]["quarter"] == {"合并表": 37, "本轮未增季报": 75}
    receipts = []
    for stage, view in (("first", first), ("next", last)):
        assert view["observation_start"] == old["observation_start"]
        targets = []
        for c, original in old["observation"]["items"].items():
            current = view["observation"]["items"][c]
            assert current["source"] == original["source"]
            for r, t in zip(
                original["progress"]["targets"],
                current["progress"]["targets"],
                strict=True,
            ):
                for field in ("target", "registered_at", "profile", "key", "point"):
                    assert t[field] == r[field]
                targets.append(t["target"])
        assert len(set(targets)) == len(targets) == 1702
        receipts.append(readers(root / ("replay-" + stage), view, prior))
    union = table(folder / "cohort.csv")
    assert len({r["code"] for r in union}) == 450
    for r, t in zip(union, table(prior / "annex/cohort.csv"), strict=True):
        assert dict(t, reason=r["reason"]) == r
        assert r["old"] == r["after"] and r["rank_change"] == (
            "0" if r["rank_old"] else ""
        )
    assert sum(bool(r["rank_old"]) for r in union) == 22
    for sample, n, both in (
        (union, 450, 43),
        ([r for r in union if r["group"] == "new"], 431, 39),
    ):
        assert len(sample) == n and sum(r["both"] == "True" for r in sample) == both
        assert sum(r["protected"] == "True" for r in sample) == 16
    assert len({r["code"] for r in table(folder / "finance.csv")}) == 112
    assert table(folder / "asset-cross.csv") == table(prior / "annex/asset-cross.csv")
    assert len(table(folder / "asset-cross.csv")) == 3166
    grid = table(folder / "grid-increment.csv")
    models = archived(folder, "models")
    for key in ("600276.SH", "688818.SH"):
        assert models[key] == load(prior / "model/results" / (key + ".json"))
        assert not (root / "model/results" / (key + ".json")).exists()
    summary = last["summary"]
    assert len(grid) == summary["new_grid"]["n"] == 864
    assert sum(bool(r["value"]) for r in grid) == summary["new_grid"]["valid"]
    assert sum(r["covers"] == "True" for r in grid) == summary["new_grid"]["covers"]
    return dict(
        assets=legacy(root, parent),
        cross=all_assets(folder, parent),
        trials=trial_checks(root, prior),
        replays=receipts,
        scan=scan(archived(folder, "audit")["000856.SZ"]["q3"]),
        summary=summary,
    )


def old_cut(root, prior):
    """把新投影显式递给三个原入口，但时间停在 R1 末次读本。"""
    from datetime import datetime
    from mt1.action_integration import value_material
    from mt1.action_report import report_sections
    from mt1.value_daily import ROOT
    from mt1.value_financial_report import company_line
    from mt1.value_shadow import company_pack

    dest = root / "replay-cut"
    if dest.resolve().is_relative_to(ROOT):
        raise ValueError("须用独立研究目录")
    dest.mkdir()
    at = load(prior / "final-continuation/published.json")["published_at"]
    projection = load(root / "published.json")
    assert at < projection["published_at"]
    summary = value_material(
        dest, note_at=projection["note_at"], outlook=projection, research_at=at
    )
    audit = summary["financial_audit"]
    assert "capital" not in audit and "recheck" not in audit
    src = ROOT / "forward" / audit["scope_epoch"] / audit["note_audit"]["asof"]
    ready = load(src / "receipt.json")["registered"]
    status = load(src / "coverage.json")["status"]
    codes = ["000419.SZ", "600210.SH", "600630.SH", "000856.SZ"]
    lines = []
    for c in codes:
        item = dict(code=c, selection=dict(cohort=str(src), status=status[c]))
        pack = company_pack(
            ROOT,
            ready,
            item,
            research_at=datetime.fromisoformat(at),
            outlook=projection,
        )
        assert "financial_facts" in pack and "note_error" not in pack
        assert "recheck_research" not in pack and "capital_research" not in pack
        lines.append(company_line(pack))
    blank = dest / "empty.md"
    blank.write_text("")
    block = dest / "companies.md"
    block.write_text("\n".join(lines))
    report = report_sections(blank, blank, block, tracking=summary)
    assert (
        projection["version"] not in report + (dest / "value-tracking.md").read_text()
    )
    (dest / "original-report.md").write_text(report)
    receipt = dict(
        companies=codes,
        at=at,
        projection=projection["published_at"],
        visible=False,
        not_published=True,
    )
    (dest / "receipt.json").write_text(json.dumps(receipt, indent=2))
    return receipt


if __name__ == "__main__":
    import sys

    if sys.argv[1] == "--old-cut":
        print(old_cut(*map(Path, sys.argv[2:])))
    else:
        print(
            json.dumps(
                check(*map(Path, sys.argv[1:])),
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
        )
