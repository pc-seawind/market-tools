"""独立手算稿：从三家季报、H1和期后公告原行抄录；不导入mt1、不读模型输入或派生系数。"""

from decimal import Decimal as D
import json
from pathlib import Path


def nums(values):
    return tuple(map(D, values.split()))


def wangsu():
    # 1225623835，1225474755；12月注销1225740641。单位元。
    return dict(
        ytd=D("3641379408.91"),
        ttm=sum(nums("3641379408.91 4660792565.47 -3491837022.99")),
        eb=sum(
            nums(
                "550536200.17 8488551.51 -25907453.21 -28389543.08 -24424074.43 -93572842.09 -1826686.09"
            )
        ),
        tick=D("19.21"),
        n=D(2495684777) - 18820500,
        balance=D("10277975203.37"),
        debt=sum(nums("785156590.54 12526292.87 15389068.74")),
        funds=sum(
            nums(
                "1111626749.22 5751033250.76 322521306.87 30207077.19 712980.88 -300000142.23 182903100"
            )
        ),
        turn=sum(
            nums(
                "1471137301.92 9535614.93 19473103.09 784793.02 -797106218.98 -77778328.12 -105578394.93 21932530.61"
            )
        ),
        fixed=D("714563362.10") + D("46443760.02"),
        rou=D("27234636.96"),
        interest=D("8488551.51"),
        tax=D(".15"),
        stress=D(".370727") - D(".345236"),
        h1=nums("2318113258.38 2350569711.17 92642066.87 16503424.99"),
        purchase=D("216424277.23") - D("149321324.46"),
        key=nums("789665169.91 205050314.17 1.221 .359189"),
        income=[
            nums(v) for v in ("4962 5551 6239", "4983 5915 6831", "5273 6175 7647")
        ],
        profit=D("564612486.32") + D("616451848.85") - D("417416841.87"),
        pe=nums("77.9167 40.0672"),
        cycle=False,
    )


def pingan():
    # 1225605762、1225449661；限制股登记1225683833，期权尚未行权。
    y = D("1130554260.73")
    eb = sum(
        nums(
            "293934568.29 84791.67 -6328873.99 -6651017.14 -4731391.94 94323.72 -5220.17"
        )
    )
    return dict(
        ytd=y,
        ttm=y + D("1189401696.18") - D("887582444.52"),
        eb=eb,
        tick=D("57.99"),
        n=D(241154114) + 2452600,
        balance=D("2141107338.72"),
        debt=D("51176729.80") + D("1074610.75"),
        funds=sum(nums("533205504.82 2026664.79 101733848")),
        turn=sum(
            nums(
                "216177763.10 323031515.66 114624268.68 94509181.55 409748108.39 -78077102.69 -145191871.78 -88954602.44 -35080846 52583416.04"
            )
        ),
        fixed=D("700252644.92") + D("69745820.22"),
        rou=D("1799899.19"),
        interest=D("84791.67"),
        tax=D("48240362.59") / D("289561552.87"),
        stress=eb / y - D("133783412.97") / D("686042802.81"),
        h1=nums("686042802.81 570425817.06 38798429.90 702582.53"),
        purchase=D("145855426.92") - D("101772727.24"),
        key=nums("132761673.76 90196071.04 1.9819 .351895"),
        income=[
            nums(v)
            for v in (
                "1597.54 2030.37 2542.8",
                "1750.27 2632.685 3374.4",
                "1903 3235 4206",
            )
        ],
        profit=sum(nums("241321190.28 241631782.44 -200909537.56")),
        pe=nums("48.9486 37.11835"),
        cycle=True,
    )


def sheet(v, side):
    y, cap, tax = v["ytd"], v["ttm"], v["tax"]
    h, prior, dep, lease = v["h1"]
    core, cost, ratio, gross = v["key"]
    g = D(".015497")
    debt = v["debt"]
    rate = (v["balance"] * D(".066897") + debt * D(".019553") * (1 - tax)) / (
        debt + v["balance"]
    )
    ret = (
        rate
        if v["cycle"]
        else v["eb"] / y * cap * (1 - tax) / (v["fixed"] + v["turn"] + v["rou"])
    )
    keep = 1 - g / ret
    sales = [i * 10**6 for i in v["income"][side + 1]]
    increment = (sales[-1] / sales[-2] - 1 - g) / 3
    for step in [2, 1, 0]:
        sales.append(sales[-1] * (1 + g + step * increment))
    annual_cost = (v["fixed"] + v["turn"]) / cap
    f = []
    # 独立展开：27–29维持额与租赁加总恰抵折摊，净投资为两项资本强度乘增量。
    for j, s in enumerate(sales):
        multiplier = (ratio * prior / h) ** min(3, j + 1)
        mix = multiplier * core / (h - core + multiplier * core)
        m = (
            v["eb"] / y
            + (mix - core / h) * (1 - cost / core - gross) * h / (h - core)
            + side * v["stress"]
        )
        if j == 0:
            q = (s - y) * (
                m * (1 - tax) + (dep - lease) / h - v["purchase"] / (y - h)
            ) - (s - cap) * v["turn"] / cap
            bridge = (
                v["funds"]
                - debt
                + (q - v["interest"] * (1 - tax) / 3) * 86 / 92
                - (y - v["eb"] - dep * y / h) / 9
            )
            f.append(q * 6 / 92)
        else:
            normal = s * m * (1 - tax) - (s - sales[j - 1]) * annual_cost
            steady = s * m * (1 - tax) * keep
            f.append(normal if j < 4 else (normal + steady) / 2 if j == 4 else steady)
    df = [(1 + rate) ** (-D(d) / 365) for d in (6, 371, 737, 1102, 1467, 1832)]
    explicit = sum(p * d for p, d in zip(f, df))
    terminal = f[-1] * (1 + g) / (rate - g) * df[-1]
    price = (explicit + terminal + bridge) / v["n"]
    # 反解不用生产程序的两点斜率法，手列恒定部分与每一元EBIT的边际系数。
    fixed = bridge + f[0] * df[0]
    coefficient = D(0)
    for j in range(1, 6):
        remain = nums("1 1 1 .5 0")[j - 1]
        fixed -= remain * (sales[j] - sales[j - 1]) * annual_cost * df[j]
        coefficient += sales[j] * df[j] * (1 - tax) * (remain + (1 - remain) * keep)
    coefficient += sales[-1] * keep * (1 - tax) * df[-1] * (1 + g) / (rate - g)
    margin = (v["tick"] * v["n"] - fixed) / coefficient
    return dict(
        cashflows=f,
        explicit=explicit,
        terminal_pv=terminal,
        bridge=bridge,
        price=price,
        wacc=rate,
        implied=margin,
        error=(fixed + margin * coefficient) / v["n"] - v["tick"],
        peer=v["profit"] * v["pe"][0] / v["n"],
        history=v["profit"] * v["pe"][1] / v["n"],
    )


def test_hand_values():
    for issuer, prices, m, peer in [
        (wangsu, "10.0285423 12.24157209 15.70697747", ".327965508", "24.02266979"),
        (pingan, "25.57122987 43.06511869 66.43243683", ".299195410", "56.6718013"),
    ]:
        for j, price in enumerate(nums(prices), -1):
            row = sheet(issuer(), j)
            assert abs(row["price"] - price) < D("1E-7")
            assert abs(row["error"]) < D("1E-22")
            assert abs(row["peer"] - D(peer)) < D("1E-7")
            if j == 0:
                assert abs(row["implied"] - D(m)) < D("1E-8")


def jiaoda(side, treasury=False, paid=True):
    """交大思诺：独立按季报、中报和累计公告，以经营投入而非程序两点拟合解根。"""
    cash, other, minority, debt, interest, book = nums(
        "42132145.37 462851388.87 1010679.81 1828981.11 265830.27 1303545817.28"
    )
    wc, fixed = nums("485097655.06 185637907.47")
    y, h, op, dep, lease = nums(
        "243243527.71 150996987.38 -10023197.28 8439698.42 711540.74"
    )
    year23, year24, year25, prior = nums(
        "359723789.21 337322219.96 402953848.13 220822143.31"
    )
    ttm = y + year25 - prior
    growth = sorted((year24 / year23, year25 / year24, y / prior))[side + 1]
    sales = [y + (year25 - prior) * growth]
    g = D(".015497")
    for step in [3, 3, 2, 1, 0]:
        sales.append(sales[-1] * (1 + g + (growth - 1 - g) * step / 3))
    core, cost = nums("67505917.44 21248655.10")
    mix = core * D("1.2496") * D("128312319.36") / h
    delta = (
        (mix / (mix + h - core) - core / h)
        * (1 - cost / core - D(".677834"))
        / (1 - core / h)
    )
    shock = max(abs(op / y + D("8553468.95") / h), D(".706268") - D(".688055"))
    q = (sales[0] - y) * (
        op / y
        + delta
        + side * shock
        + (dep - lease) / h
        - (D("10150651.19") - D("8470356.59")) / (y - h)
    ) - (sales[0] - ttm) * wc / ttm
    after_tax = D(".85")
    w = (book * D(".066897") + interest * 4 / 3 * after_tax) / (book + debt)
    reserve = (y - op - dep * y / h) / 9
    # 累计公告已含首笔；不重复扣3056259元，不改直接总股数。
    intercept = (
        cash
        + other
        - debt
        - minority
        - reserve
        + (q - interest * after_tax / 3) * 86 / 92
        - (17710379 if paid else 0)
    )
    n = 86933400 - (869600 if treasury else 0)
    df = [(1 + w) ** (-D(d) / 365) for d in (6, 371, 737, 1102, 1467, 1832)]
    intercept += q * 6 / 92 * df[0]
    coefficient = D(0)
    for j in range(1, 6):
        diff = sales[j] - sales[j - 1]
        normal = nums("1 1 1 .5 0")[j - 1]
        intercept -= df[j] * normal * (diff * wc + max(diff, 0) * fixed) / ttm
        coefficient += df[j] * sales[j] * after_tax * (1 - (1 - normal) * g / w)
    coefficient += df[-1] * sales[-1] * after_tax * (1 + g) / w
    root = (D("19.82") * n - intercept) / coefficient
    return dict(
        margin=root,
        check=(intercept + root * coefficient) / n,
        slope=coefficient / n,
        intercept=intercept / n,
    )


def action_sheet(side):
    ws, pa = wangsu(), pingan()
    a, b = sheet(ws, side), sheet(pa, side)
    # 1225677870：先移出3亿元，计一次权利。与申购、行权、转股不得重复加总。
    liquid = a["price"] * ws["n"] - 300000000
    swapped = [(liquid + v) / ws["n"] for v in (0, 150000000, 300000000)]
    # 1225605750 p4、19 和 1225605754 p1–2：满募、4月末到账，24个月投入。
    rate = b["wacc"]
    raised = 1300000000 / (1 + rate) ** (D(126) / 365)
    sales = pa["income"][side + 1]
    expansion = [
        (v - u) * 10**6 * pa["fixed"] / pa["ttm"] for u, v in zip(sales, sales[1:])
    ]
    projects = []
    for spend in [
        [max(0, 500000000 - v) for v in expansion],
        [500000000] * 2,
        [523645600] * 2,
    ]:
        extra = sum(v / (1 + rate) ** (D(t) / 365) for v, t in zip(spend, (371, 737)))
        for issued in [72346234, 36173117]:
            projects.append(
                (b["price"] * pa["n"] + raised - extra) / (pa["n"] + issued)
            )
    return dict(
        wangsu=swapped,
        pingan=projects,
        jiaoda=jiaoda(side),
        ex_stock=jiaoda(side, True),
    )


def test_action_hand():
    current = jiaoda(0)
    assert abs(current["margin"] - D(".19782719288")) < D("1e-10")
    assert abs(current["check"] - D("19.82")) < D("1e-20")
    assert abs(
        jiaoda(0, paid=False)["intercept"]
        - current["intercept"]
        - D(17710379) / 86933400
    ) < D("1e-20")
    assert abs(action_sheet(0)["pingan"][0] - D("36.8713359")) < D("1e-7")


def compare_actions(base):
    def cases(code):
        return json.loads(
            (base / "results" / (code + ".json")).read_text(), parse_float=D
        )["cases"]

    a, b, c = map(cases, ("300017.SZ", "001359.SZ", "300851.SZ"))
    for side, label in enumerate(("熊", "基", "牛"), -1):
        values = action_sheet(side)
        assert a[label]["bridge"]["paid"] == D("417097042.23")
        assert b[label]["bridge"]["paid"] == -101733848
        assert c[label]["bridge"]["paid"] == 17710379 and "dcf" not in c[label]
        for sample, prices in [(a, values["wangsu"] * 2), (b, values["pingan"])]:
            for z, price in zip(sample[label]["action_cases"], prices, strict=True):
                assert abs(z["value"] - price) < D("1e-10")
        for k, result in [
            ("jiaoda", c[label]),
            ("ex_stock", c[label]["action_cases"][0]),
        ]:
            assert abs(values[k]["margin"] - result["reverse"]["margin"]) < D("1e-12")
        print(
            json.dumps(dict(scenario=label, **values), default=str, ensure_ascii=False)
        )


if __name__ == "__main__":
    import sys

    for code, issuer in [("300017.SZ", wangsu), ("001359.SZ", pingan)]:
        output = json.loads(
            (Path(sys.argv[1]) / "results" / (code + ".json")).read_text(),
            parse_float=D,
        )
        for j, label in enumerate(("熊", "基", "牛"), -1):
            hand = sheet(issuer(), j)
            actual = output["cases"][label]
            for v, k in [
                ("price", "value"),
                ("explicit", "explicit"),
                ("terminal_pv", "terminal_pv"),
            ]:
                assert abs(hand[v] - actual["dcf"][k]) < D("0.001")
            for i, r in enumerate(actual["flows"]):
                assert abs(hand["cashflows"][i] - r["future"]) < D("0.001")
            assert abs(hand["implied"] - actual["reverse"]["margin"]) < D("1E-12")
            for key in ("history", "peer"):
                assert abs(hand[key] - output["relative"][key]["value"]) < D("1E-8")
            print(
                json.dumps(
                    dict(code=code, scenario=label, **hand),
                    default=str,
                    ensure_ascii=False,
                )
            )

    if "--actions" in sys.argv[2:]:
        compare_actions(Path(sys.argv[1]))
