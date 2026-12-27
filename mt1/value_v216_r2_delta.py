"""V2.16 R2 分片：在已保存的压力点上换末年冲击，不调用原构模函数。"""

if __package__:
    from .value_v216_cycle import pivot

NINE = "grossprofit_margin:20250930→20260930"
POOL = "grossprofit_margin:FY21-25相对FY23-25"


def margin_source(facts, assumptions):
    """还原 operating_path 的 max 顺序（并列取首项），只用于已登记的回摆场景。"""
    x = facts["x"]
    p = x["periods"]
    delta = (
        p["20260930"]["grossprofit_margin"] - p["20250930"]["grossprofit_margin"]
    ) / 100
    half = assumptions["margin"] - x["history"]["ebit"] / x["h1_sales"]
    driver = NINE if abs(delta) > abs(half) else "margin:H1经营差"
    return dict(
        driver="资产剔除" if facts.get("asset_special") else driver,
        half=half,
        nine=delta,
    )


def overlap(driver, span, source, target):
    """闭区间；None 表示延至稳态。"""
    return (
        driver == source
        and (span[1] is None or target[0] <= span[1])
        and (target[1] is None or span[0] <= target[1])
    )


def revise(row, t, info, last, shares):
    # 本批原压力贯穿显式期和稳态；新情景仅从末年开始。
    stress = row["stress"]
    source = {"九月同比回摆": NINE, "五年相对三年": POOL}[row["scenario"]]
    driver = {
        "专项": info["driver"],
        "专项联合": info["driver"],
        "基档": "无",
        "联合": "固定1pp",
        "回报联动": "固定1pp",
    }[stress]
    if driver == "资产剔除" and stress == "专项联合":
        driver = "资产剔除及固定1pp"
    requested = float(row["change"])
    prior = -t["loss"]
    same = overlap(driver, info["span"], source, (last["year"], None))
    reference = float(row["margin"])
    action = "异源或不重合沿用"
    if same:
        # 还原同源冲击前的参考率。方向相同，原压力已经给足一次；
        # 方向相反，从原负向压力换到参考率之上的一次回摆。
        reference -= prior
        if info["nine"] > 0:
            action, shift = "同向只计一次", 0.0
        else:
            action, shift = "反向替换", requested - prior
        metrics = pivot(t, last, shift, shares, float(row["price"]))
        row.update(metrics)
    row.update(
        driver=driver,
        driver_start=info["span"][0],
        driver_end="稳态",
        half_gap=info["half"],
        nine_delta=info["nine"],
        scenario_source=source,
        scenario_start=last["year"],
        scenario_end="稳态",
        resolution=action,
        prior_change=prior,
        requested_change=requested,
        reference="同源扣减前" if same else "原压力后",
        reference_margin=reference,
        net_from_reference=requested,
        final_margin=float(row["margin"]) + float(row["change"]),
        required_from_reference=float(row["required_margin"]) - reference,
    )
    return row


def split_capital(job):
    cap, base, pressure = job["capital"], job["base"], job["joint"]
    out = dict(
        market_equity=cap["equity"],
        debt=cap["debt"],
        debt_weight=cap["debt_weight"],
        shares=job["shares"],
        equity_unit="人民币元；股数为股；每股为元/股",
        equity_basis="市值作债权重分母权益；基档DCF股权现值除股数",
        capital_scope=job["scope"],
    )
    if job["short"]:
        out.update(
            {
                "partial_" + field: cap[field]
                for field in ("beta", "ke", "kd", "shield", "equity_leg", "debt_leg")
            }
        )
        out.update(
            partial_wacc=cap["wacc"],
            partial_n=cap["n"],
            partial=base.get("value"),
            partial_dcf_equity=base.get("equity"),
            partial_reason=base.get("reason"),
            partial_joint=pressure.get("value"),
            partial_joint_reason=pressure.get("reason"),
        )
    else:
        out.update(
            dcf_equity=base.get("equity"),
            联合=pressure.get("value"),
            联合_missing=pressure.get("reason"),
        )
    return out


def calculate(job, flow, perpetuity):
    paths = []
    for row in job["rows"]:
        if row["scenario"]:
            row = revise(
                row,
                job["tests"][row["stress"]],
                job["origin"],
                job["last"],
                job["shares"],
            )
        else:
            row.update(resolution="沿用失败")
        paths.append(row)
    return dict(
        code=job["code"],
        slot=job["slot"],
        key=job["key"],
        window=split_capital(job),
        paths=paths,
    )
