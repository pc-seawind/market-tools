"""只为新增资料计算。日、周样本直接取已登记斜率，不重跑旧格。"""

if __package__:
    from .value_outlook_model import assumptions, operating_path, relative
    from .value_joint_model import weighted
    from .value_v213_model import experiment
    from .value_v212_model import cell


def calculate(job, flow, perpetuity):
    x = job["x"]
    a = assumptions(x)
    g = x["rates"]["rf"]
    driver = operating_path(x, a, 0, g)
    job.update(a=a, stress=driver["margin_stress"], project=x["project_h1"])
    debt = job["debt"]
    kd = x["interest"] * 4 / 3 / debt if debt else None
    windows = {}
    # 同一批缓存只有短段时，不以 3Y / 5Y 名义重复计算。
    for period, w in job["windows"].items():
        curves = {}
        for name, key in [("全窗", "daily"), ("周频", "weekly")]:
            fit = w[key]
            if "beta" not in fit:
                curves[name] = dict(n=fit["n"], reason=fit["reason"])
                continue
            curves[name] = dict(
                weighted(
                    x["rates"], fit["beta"], debt, x["market_equity"], kd, a["tax"]
                ),
                n=fit["n"],
            )
        windows[period] = experiment(job, period, curves)
    # 主窗基档作纯折现对照，只替换折现率，保留增量回报与经营流。
    main = next(iter(windows.values()))["全窗"].get("sides", {}).get("基")
    if main and "flows" in main:
        ref = dict(job, old=dict(flows={"基": main["flows"]}, paths=main["paths"]))
        for rates in windows.values():
            for case in rates.values():
                if "tests" not in case:
                    continue
                w = case["capital"]["wacc"]
                pure = (
                    main["value"]
                    if w == main["wacc"]
                    else cell(ref, w, g, main["roic"], fixed=True)["value"]
                )
                linked = case["tests"]["基档"]["value"]
                case["attribution"] = dict(
                    old=main["value"],
                    pure=dict(value=pure),
                    discount=pure - main["value"] if pure is not None else None,
                    reinvest=linked - pure if None not in (linked, pure) else None,
                )
    return dict(
        code=job["code"],
        issuer=x["code"],
        price=x["price"],
        windows=windows,
        relative=job["relative"] if "relative" in job else relative(x),
        assumptions=a,
        specific=job["stress"],
        driver=driver,
    )
