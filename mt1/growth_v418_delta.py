"""新证据冲击：不覆盖首轮，按新增情景单独结算。"""

if __package__:
    from .growth_v418_worker import scenario, annual


def calculate(x, flow=None, perpetuity=None):
    a = x["a"]
    out = {}
    if x["code"] == "000933.SZ":
        p = dict(x["p"], al=0.6878, coal=0.1263)
        for label in ("base", "stress"):
            out[label] = scenario(a, p, label == "stress")
    else:
        # 观察净回款延长一季造成的独立增量；其余经营路径不变
        path = x["path"]
        out["delay_only"] = annual(a, path, 0.1, 30)[1]
        # 对有采购风险的存储：期初准备=0，年内先计提、再转回或结转；
        # 原毛成本已含采购，销售时抵销已提，非现金变动反向调回。
        if "mix" in x["p"]:
            reserve = x["inv"] * 0.1
            out["reserve"] = [
                dict(q="27Q1", expense=reserve, addback=reserve, balance=reserve),
                dict(
                    q="27Q2",
                    expense=-reserve * 0.4,
                    addback=-reserve * 0.4,
                    balance=reserve * 0.6,
                ),
                dict(
                    q="27Q3", expense=-reserve * 0.6, addback=-reserve * 0.6, balance=0
                ),
            ]
    return dict(code=x["code"], out=out)


if __name__ == "__main__" and __package__:
    from .growth_v418 import ROOT, read, base, w, dispatch, lock
    from . import growth_v418_delta as layer

    with lock(ROOT, blocking=False):
        jobs = []
        for c, x in read(ROOT / "panel.json")["jobs"].items():
            path = [
                (r["s"], r["m"])
                for r in read(ROOT / "six/results" / (c + ".json"))["base"][1]
            ]
            jobs.append(
                (c, dict(a=x["a"], p=x["p"], path=path, inv=x["hist"][-1]["inv"]))
            )
        dispatch(
            ROOT, "delta", base, jobs, layers=(w, layer), version="growth.v4.18-fact"
        )
