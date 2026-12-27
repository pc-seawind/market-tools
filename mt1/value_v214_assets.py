"""资产账：原经营格只读。金额元，税务成本用累计利得倒推的代理而非税单。"""

from decimal import Decimal as D
from pathlib import Path

from .research_work import read
from .value_v213 import table
from .value_note_source import now
from .value_panel_model import margins


def sale(gross, basis, rate, fee, parent_share):
    """仅用于明确的处置条件；损失不预支抵税，缺成本/费用不伪造到账。"""
    if None in (gross, basis, rate, fee, parent_share):
        return None
    return (gross - max(D(0), gross - basis) * rate - fee) * parent_share


def break_even(required, other, basis, rate, shares):
    """费用前，需要上市股交付的净值。仅对增值部分计一次税。"""
    need = max(D(0), required - other)
    gross = need if need <= basis else basis + (need - basis) / (1 - rate)
    return gross / shares


def book(lots, paper):
    rate = D(lots["rate"])
    tax = D(lots["tax"]["h1"])
    rem = lots["remainder"]
    price = D(rem["price"]) if "price" in rem else D(rem["gross"]) / rem["sold"]
    left = price * rem["shares"]
    calc = dict(
        disposal_reference=str(price),
        remaining_at_old_terms=str(left),
        sold_reference=str(price * rem["sold"]),
        executable_net=None,
        unknown="缺执行报价、实际税费、限制与可分配回款；仅列明示条件，非上下界",
    )
    scenarios = {}
    if "market" in lots:
        bank = lots["market"]
        shares = bank["shares"]
        quotes = {
            r["row"]["trade_date"]: D(r["row"]["close"])
            for r in paper["details"]["bank"]
        }
        basis = quotes["20260630"] * shares - D(bank["h1_gain"])
        unlisted_basis = left - D(rem["h1_gain"])
        after = sale(left, unlisted_basis, rate, 0, 1)
        calc.update(
            bank_basis=str(basis),
            unlisted_basis=str(unlisted_basis),
            unlisted_after=str(after),
            prices={k: str(v) for k, v in quotes.items()},
            dtl_residual=str(tax - D(lots["tax"]["gain"]) * rate),
        )
        # 逐笔税与原合并 DTL 代理并存，不抹平原表差异。
        for day in ("20260930", "20261225"):
            bank_net = sale(quotes[day] * shares, basis, rate, 0, 1)
            scenarios[day + "逐项税后"] = bank_net + after
            scenarios[day + "银行独立税后"] = bank_net
    else:
        items = {
            k: dict(
                carry=v, gain=g, basis=str(D(v) - D(g)), net=str(D(v) - rate * D(g))
            )
            for k, v, g in lots["equities"]
        }
        net = sum(D(x["net"]) for x in items.values())
        rest = sum(D(x) for _, x in lots["associates"])
        calc.update(
            equity=items,
            other_h1=str(rest),
            h1_roll=str(D(rem["start"]) + D(rem["profit"]) - D(rem["dividend"])),
            receipt_gap=str(D(rem["gross"]) - D(rem["received"])),
            disposal_cash_net=str(D(rem["received"]) - D(rem["out_cash"])),
            dtl_residual=str(tax - D(lots["tax"]["gain"]) * rate),
        )
        # 独立假设，不把九月底长投合计与六月各分项相加。
        scenarios["权益工具税后+新材出表重估额"] = net + D(rem["fair"])
        scenarios["权益工具税后+新材旧同价+其余六月长投"] = net + left + rest
        for label, x in items.items():
            scenarios["仅" + label + "税后"] = D(x["net"])
    return calc, scenarios


def compare(old, shares, net, name, occupation=0):
    """替换同一格的资产腿；占款在余现取正部之前落账。"""
    recognize = old["recognize_cash"] == "True"
    free = float(old["free"])
    # 旧剔除行 adjustment=free-debt-nci。无余现行也应从原始余额起算。
    after = free - occupation
    retained = after if recognize else min(0, after)
    debt_nci = free - float(old["adjustment"])
    ev, price = float(old["ev"]), float(old["price"])
    required = price * shares - ev - retained + debt_nci
    value = (ev + retained + net - debt_nci) / shares
    return dict(
        asset=name,
        net=net,
        occupation=occupation,
        retained=retained,
        required_net=required,
        headroom=net - required,
        **margins(price, value),
    )


def annotate(r, gross, proxy):
    need = float(r["required_net"])
    head = float(r["headroom"])
    return dict(
        r,
        need_book=need / gross,
        need_proxy=need / proxy,
        shortfall=max(0, -head),
        loss_room=max(0, head),
        need_scenario=need / float(r["net"]) if float(r["net"]) > 0 else None,
    )


def assets(root, parent, config):
    refs = read(parent / "annex/references.json")
    docs = {r["doc"]: r for r in refs["documents"]}
    lots = read(config)
    records = {}
    rows = []
    for c, item in lots.items():
        paper = read(parent / "papers" / (c + ".json"))
        shares = read(parent / "model/inputs" / (c + ".json"))["facts"]["x"]["shares"]
        calc, scenarios = book(item, paper)
        evid = {}
        for key, spans in item["evidence"].items():
            doc = (
                docs[key]
                if key in docs
                else read(root / "raw/documents" / (key + ".json"))
            )
            pages = Path(doc["text"]).read_text().split("\f")
            lines = {}
            for span in spans.split():
                p, pair = span.split(":")
                lo, hi = map(int, pair.split("-"))
                lines[span] = pages[int(p) - 1].splitlines()[lo - 1 : hi]
            evid[key] = dict(source=doc, lines=lines)
        records[c] = dict(
            input=item,
            calculations=calc,
            sources=evid,
            shares=shares,
            old=paper["assets"],
            at=now(),
        )
        gross = paper["assets"]["九月账面"]
        bank = item.get("market")
        proxy = paper["assets"]["九月税后" if bank else "含长投税后"]
        prior = table(parent / "assets.csv")
        for i, r in enumerate(prior, 2):
            if r["code"] != c:
                continue
            base = dict(source=f"{parent}/assets.csv:{i}", **r)
            rows.append(
                annotate(
                    dict(base, origin="原格", occupation=0, retained=r["free"]),
                    gross,
                    proxy,
                )
            )
            if r["asset"] != "剔除" or r["cost"] not in ("全窗", "周频"):
                continue
            # 专项已定义全部剔除的，不恢复股权。
            if bank and r["stress"] in ("专项", "专项联合"):
                continue
            meta = {
                k: base[k]
                for k in (
                    "code",
                    "key",
                    "price",
                    "source",
                    "window",
                    "cost",
                    "stress",
                    "recognize_cash",
                    "ev",
                )
            }
            for label, z in scenarios.items():
                new = compare(r, shares, float(z), label)
                if bank:
                    other = D(calc["unlisted_after"]) if "逐项" in label else D(0)
                    new["critical"] = str(
                        break_even(
                            D(str(new["required_net"])),
                            other,
                            D(calc["bank_basis"]),
                            D(item["rate"]),
                            bank["shares"],
                        )
                    )
                rows.append(annotate(dict(meta, origin="新条件", **new), gross, proxy))
            if not bank:
                for label, net in {**paper["assets"], **scenarios}.items():
                    # 按全额另付、暂不可收回且未计入九月现金的条件；从承认余现格读原始余额。
                    orig = dict(r)
                    if orig["recognize_cash"] == "False":
                        full = next(
                            z
                            for z in prior
                            if z["code"] == c
                            and z["asset"] == "剔除"
                            and z["recognize_cash"] == "True"
                            and all(z[k] == r[k] for k in ("window", "cost", "stress"))
                        )
                        orig.update(free=full["free"], adjustment=full["adjustment"])
                    new = compare(
                        orig,
                        shares,
                        float(net),
                        label,
                        occupation=float(item["assistance_if_paid"]),
                    )
                    rows.append(
                        annotate(dict(meta, origin="资助另付条件", **new), gross, proxy)
                    )
    return records, rows
