"""从旧桥的必要净额出发，历史交易只构成条件参数，非可执行报价。"""

from decimal import Decimal as D

AIR = "中航民用航空电子"


def settlement(total_k, reported, sold, other, keep):
    residual = total_k * 1000 - reported
    return dict(
        sold=sold,
        other=other,
        keep=keep,
        reported=reported,
        unit=str(D(reported) / sold),
        conditional_residual=residual,
        implied=str(D(residual) / other),
        half_step=str(D(500) / other),
        executable=None,
    )


def after_tax(gross, basis, rate):
    return gross - max(gross - basis, 0) * rate


def before_tax(net, basis, rate):
    return max(0, net) + max(net - basis, 0) * rate / (1 - rate)


def vc_delta(proceeds, reference, minority):
    # 原集团桥已扣全部少数。仅对相对税后账面的变动做分享。
    return (proceeds - reference) * minority


def line(
    r,
    lot,
    other,
    cash,
    gross,
    basis,
    quantity,
    label,
    minority=0,
    reference=0,
    limit=None,
):
    rate = D(lot["input"]["rate"])
    price = D(r["price"])
    claim = vc_delta(cash, reference, minority)
    amount = cash - claim
    target = D(r["required"]) - other
    needed = max(0, (target - reference * minority) / (1 - minority))
    critical = before_tax(needed, basis, rate)
    head = amount - target
    back = after_tax(critical, basis, rate)
    check = other + back - vc_delta(back, reference, minority) - D(r["required"])
    return dict(
        branch=label,
        other_net=other,
        gross=gross,
        proxy_basis=basis,
        proxy_tax=gross - cash,
        net_before_share=cash,
        change_nci=claim,
        recognized=amount,
        net_total=other + amount,
        need_remaining=target,
        need_pre_share=needed,
        need_gross=critical,
        critical_unit=critical / quantity,
        gross_unit=gross / quantity,
        headroom=head,
        fee_parent=head if head >= 0 else None,
        fee_before_share=head / (1 - minority) if head >= 0 else None,
        shortfall=max(0, -head),
        needed_fraction=needed / cash if cash > 0 else None,
        back_headroom=check,
        value=price + head / lot["shares"],
        covers=head >= 0,
        flip=(head >= 0) != (r["covers"] == "True"),
        status="既已覆盖"
        if target <= 0
        else "渠道不足"
        if limit is not None and needed > limit
        else "条件反解",
    )


def branches(r, lot, bank, chain):
    terms = lot["calculations"]
    if bank:
        if r["asset"] != "20261225银行独立税后":
            return
        b = D(terms["unlisted_basis"])
        n = bank["keep"]
        for other, desc in [(D(r["net"]), "银行税后"), (D(0), "银行剔除")]:
            for label, p in [
                ("合计差额条件", D(bank["implied"])),
                ("已售合同条件", D(bank["unit"])),
            ]:
                gross = p * n
                net = after_tax(gross, b, D(lot["input"]["rate"]))
                item = line(r, lot, other, net, gross, b, n, desc + "+" + label)
                if label == "合计差额条件":
                    for sign, key in [(-1, "minus500"), (1, "plus500")]:
                        item[key] = (
                            after_tax(
                                gross + sign * n * D(bank["half_step"]),
                                b,
                                D(lot["input"]["rate"]),
                            )
                            - item["need_remaining"]
                        )
                item["vs_contract"] = net - D(terms["unlisted_after"])
                # 包括门槛对银行持股净额的敏感性；银行剔除时只列五八。
                if other:
                    item["bank_critical"] = (
                        before_tax(
                            D(r["required"]) - net,
                            D(terms["bank_basis"]),
                            D(lot["input"]["rate"]),
                        )
                        / lot["input"]["market"]["shares"]
                    )
                yield item
    elif AIR in r["asset"]:
        a = terms["equity"][AIR]
        other = D(r["net"]) - D(a["net"])
        ref = D(a["net"])
        m = D(chain["minority"])
        b = D(chain["invested"])
        # 数量为一个15%整包，非股数。无当期股本证明不造每股价格。
        for label, gross in [("持有成本转让", b), ("账面转让", D(a["carry"]))]:
            net = after_tax(gross, b, D(lot["input"]["rate"]))
            rec = line(r, lot, other, net, gross, b, 1, label + "·仅差额穿透", m, ref)
            rec["direct_economic"] = net * D(chain["direct"])
            rec["indirect_economic"] = net * D(chain["indirect"])
            rec["critical_per_pct"] = rec["need_gross"] / D(chain["pct"])
            yield rec
        # 若仅能原额归还内部往来：不另加母公司应收、不将还债当作分红，不释放合并少数。
        cap = D(chain["receivable"])
        rec = line(r, lot, other, cap, cap, b, 1, "仅偿母公司往来", limit=cap)
        rec.update(
            gross=None,
            gross_unit=None,
            proxy_tax=None,
            critical_unit=None,
            need_gross=None,
            back_headroom=None,
        )
        yield rec


def calculate(job, flow, perpetuity):
    rows = []
    for r in job["rows"]:
        for item in branches(r, job["lot"], job["settlement"], job["chain"]):
            record = {
                k: r[k]
                for k in (
                    "code",
                    "period",
                    "method",
                    "stress",
                    "recognize_cash",
                    "reloan",
                    "return_500",
                    "return_450",
                    "new_950",
                    "price",
                    "required",
                    "asset",
                    "retained",
                    "ev",
                    "line",
                )
            }
            record.update(
                parent_headroom=r["headroom"], parent_covers=r["covers"], **item
            )
            rows.append(
                {k: str(v) if isinstance(v, D) else v for k, v in record.items()}
            )
    return dict(code=job["code"], rows=rows)
