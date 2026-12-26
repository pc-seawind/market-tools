"""独立手算稿：从两份季报和H1原行抄录；不导入mt1、不读模型输入或派生系数。"""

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
