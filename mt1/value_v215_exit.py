"""已有 EV 只引用。退出成本与留存资金以归母净额为单位反求，不认作已实现。"""

from itertools import combinations, product
from decimal import Decimal as D


def needed_price(need, other, basis, shares, rate):
    net = max(0, need - other)
    return (net + max(0, net - basis) * rate / (1 - rate)) / shares


def proportional(need, lots, tax):
    """各项同倍率替换账面，逐项计正增值；按税基折点解析反解。"""
    pieces = sorted((basis / book, book, basis) for book, basis in lots)
    slope = sum(v for _, v, _ in pieces)
    intercept = 0
    for point, v, b in pieces:
        if need <= intercept + point * slope:
            break
        slope -= tax * v
        intercept += tax * b
    return max(0, (need - intercept) / slope)


def calculate(job, flow, perpetuity):
    lot = job["lot"]
    bank = "market" in lot["input"]
    rate = D(lot["input"]["rate"])
    calc = lot["calculations"]
    # 同窗旧净值及实际可用余额；有正余现但选择不认时，真实余额仍先吸收后续占款。
    rows = job["rows"]
    by = {(r["stress"], r["recognize_cash"], r["origin"], r["asset"]): r for r in rows}
    results = []
    for (stress, keep, origin, asset), old in by.items():
        if origin != "原格" or asset != "剔除":
            continue
        free = D(by[stress, "True", origin, asset]["free"])
        retained0 = D(old["retained"])
        need0 = D(old["required_net"])
        remove = bank and stress in ("专项", "专项联合")
        if bank:
            names = ["剔除"] if remove else ["20261225银行独立税后", "20261225逐项税后"]
            moves = [(0, 0, 0, 0), (0, 0, 0, 15092201477)]
        else:
            names = [*by_names(calc)]
            moves = [
                (a, b, d, 0)
                for a, b, d in product((0, 500000000), (0, 450000000), (0, 950000000))
            ]
        for a, b, d, redeploy in moves:
            change = D(a + b - d - redeploy) / 100
            # 旧两笔均收且又全付与均未发生是不同事实路径但同一个资本点
            retained = free + change if keep == "True" else min(0, free + change)
            need = need0 - (retained - retained0)
            for name in names:
                extra = {}
                if bank:
                    base = by[stress, keep, "原格" if remove else "新条件", name]
                    net = D(base["net"])
                    if not remove:
                        unlisted = D(calc["unlisted_after"]) if "逐项" in name else 0
                        shares = lot["input"]["market"]["shares"]
                        basis = D(calc["bank_basis"])
                        unit_net = (net - unlisted) / shares
                        extra.update(
                            critical_bank=needed_price(
                                need, unlisted, basis, shares, rate
                            ),
                            shares_needed_at_quote=max(0, need - unlisted) / unit_net,
                            unlisted_needed=max(0, need - (net - unlisted)),
                        )
                else:
                    terms = calc["equity"]
                    lots = [(D(terms[k]["carry"]), D(terms[k]["basis"])) for k in name]
                    net = sum(D(terms[k]["net"]) for k in name)
                    if len(name) == 3:
                        base = by[stress, keep, "原格", "权益工具税后"]
                    elif len(name) == 1:
                        base = by[stress, keep, "新条件", "仅" + name[0] + "税后"]
                    else:
                        base = None
                    extra.update(
                        critical_multiple=proportional(need, lots, rate),
                        gross=sum(v for v, basis in lots),
                    )
                head = net - need
                reuse = base if retained == retained0 else None
                if (
                    not bank
                    and base
                    and retained
                    == D(by[stress, keep, "资助另付条件", base["asset"]]["retained"])
                ):
                    if not reuse:
                        reuse = by[stress, keep, "资助另付条件", base["asset"]]
                p = D(old["price"])
                value = D(reuse["value"]) if reuse else p + head / lot["shares"]
                record = dict(
                    code=old["code"],
                    period=old["window"],
                    method=old["cost"],
                    stress=stress,
                    recognize_cash=keep,
                    ev=old["ev"],
                    price=p,
                    parent_line=old["line"],
                    asset=name if bank else "+".join(name),
                    net=net,
                    free=free,
                    retained=retained,
                    old_required=need0,
                    return_500=a // 100,
                    return_450=b // 100,
                    new_950=d // 100,
                    reloan=D(redeploy) / 100,
                    required=need,
                    headroom=head,
                    cost_room=head if head >= 0 else None,
                    shortfall=max(0, -head),
                    need_free=retained0 + need0 - net,
                    required_fraction=max(0, need) / net if net > 0 else None,
                    old_effect=retained - retained0,
                    reference=reuse["line"] if reuse else None,
                    value=value,
                    covers=value >= p,
                    safety=1 - p / value if value > 0 else None,
                    upside=value / p - 1,
                    **extra,
                )
                results.append(
                    {k: str(v) if isinstance(v, D) else v for k, v in record.items()}
                )
    return dict(code=job["code"], rows=results)


def by_names(calc):
    for n in (1, 2, 3):
        yield from combinations(calc["equity"], n)
