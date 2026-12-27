"""按组合去重；用原设备回执中的模型和风险行，不重新拟合。"""

from pathlib import Path
from .research_work import read
from .value_v213 import table
from .value_v214_projection import archived
from .value_v214_annex import compressed
from .value_v214_windows import SLOTS
from .value_range_report import csv_rows
from .value_v216 import dispatch, TC, ZJ
from . import value_v216_cycle as calc

FOCUS = {
    TC: ("商业零售收缩、贷款释放；不将股利视为毛利", "14:1-36 107:46-54"),
    ZJ: ("紫江新材出表，价差与回款分离，停止合并毛差外推", "7:5-8 64:10-47 91:18-29"),
    "300832.SZ": (
        "国内装机与试剂复购不同步，海外试剂放量",
        "16:44-49 17:6-10 17:21-27",
    ),
    "600309.SH": ("量价同增、原料上涨，价差周期", "8:7-16 10:40-48"),
    "000737.SZ": ("铜价与阴极铜量价，跨扩产段仅保留同期回摆", "8:10-19 13:48-55"),
}


def sample(risk, method):
    freq = "daily" if method == "全窗" else "weekly"
    n = risk[freq]["n"]
    status = (
        "上市不足"
        if risk["short_listing"]
        else ("同日有缺" if risk["daily"]["n"] < risk["required"] else "完整")
    )
    return dict(
        status=status,
        n=n,
        start=risk["start"],
        end=risk["end"],
        first=risk["first"],
        last=risk["last"],
        expected_days=risk["required"],
        se=risk[freq].get("hc1"),
        interval=risk[freq].get("interval"),
        beta_ref=risk[freq].get("beta"),
        daily_early=risk.get("early", {}).get("beta"),
        daily_late=risk.get("late", {}).get("beta"),
        split=risk.get("split"),
        raw_daily=risk.get("raw", {}).get("beta"),
        ex_event_daily=risk.get("event_free", {}).get("beta"),
        robust=risk.get("sen" if freq == "daily" else "week_sen"),
    )


def capital(root, data):
    a = data / "value-a0d6/annex"
    b = data / "value-a0d6-r2/annex"
    e = data / "value-eb76/v213/annex"
    base = {r["key"]: r for r in table(e / "profiles.csv")}
    later = {r["key"]: r for r in table(a / "windows.csv")}
    axes = {(r["key"], r["period"], r["method"]): r for r in table(b / "axes.csv")}
    stocks = archived(a, "refs")["stocks"]
    peers = archived(a, "peers")["samples"]
    f = root / "annex"
    context = {}

    def jobs():
        for key, r in (base | later).items():
            c = r["code"]
            path = Path(r["origin"] if key in later else r["source"])
            inp = path.parents[1] / "inputs" / path.name
            item = read(inp)
            facts = item["facts"]
            x = facts["x"]
            result = read(path)
            risks = stocks[c]["result"]["windows"] if c in stocks else facts["windows"]
            layers = dict(v213=key in base, v215=key in later, layer=r["layer"])
            context[key] = dict(
                code=c,
                name=r["name"],
                source=str(path),
                input=str(inp),
                input_at=item["at"],
                model_at=result["computed_at"],
                layers=layers,
                industry=x.get("industry"),
                profile=x["profile"],
                hist=x["history"],
                periods=x["periods"],
                rates=x["rates"],
                risk=risks,
                short=x.get("windows"),
                peers=peers.get(key, facts.get("groups")),
                relative=result.get("relative"),
                shares=x["shares"],
            )
            cases = []
            for period, method in SLOTS:
                slot = period + method
                info = sample(risks[period], method)
                case = result["windows"].get(period, {}).get(method, {})
                row = dict(
                    code=c,
                    key=key,
                    slot=slot,
                    name=r["name"],
                    price=x["price"],
                    **layers,
                    **info,
                    segment=x["profile"]["segment"],
                    source=str(path),
                    input_at=item["at"],
                )
                if c in FOCUS:
                    row["phase"] = FOCUS[c][0]
                for stage, t in x.get("windows", {}).items():
                    row["short" + stage] = t.get("beta")
                credit = axes.get((key, period, method))
                if credit:
                    row.update(
                        {
                            k: v
                            for k, v in credit.items()
                            if k.startswith(("无盾", "仅AAA", "再杠杆"))
                        }
                    )
                else:
                    for name, v in result["windows"][period].items():
                        if name in ("无盾", "仅AAA", "行业", "收缩") or name.startswith(
                            "再杠杆"
                        ):
                            for k in ("beta", "n", "wacc", "reason"):
                                row["日" + name + k] = v["capital"].get(k)
                            row["日" + name + "V"] = (
                                v.get("tests", {}).get("基档", {}).get("value")
                            )
                task = dict(row=row, status=info["status"], slot=slot)
                if info["status"] == "上市不足":
                    row["reason"] = "仅区间内参考，不作完整窗"
                    row["partial"] = case.get("tests", {}).get("基档", {}).get("value")
                else:
                    z = case["sides"]["基"]
                    row.update(**{k: v for k, v in case["capital"].items() if k != "n"})
                    row.update(
                        {
                            k: z.get(k)
                            for k in (
                                "g",
                                "roic",
                                "spread",
                                "retained",
                                "terminal_weight",
                                "terminal_pv",
                                "ev",
                                "equity",
                                "value",
                                "reason",
                            )
                        }
                    )
                    row["reverse"] = z.get("reverse")
                    task.update(base=z, capital=case["capital"], tests=case["tests"])
                cases.append(task)
            yield (
                key,
                dict(
                    periods=x["periods"],
                    evidence=c in FOCUS,
                    comparable=c not in (ZJ, "000737.SZ"),
                    price=x["price"],
                    shares=x["shares"],
                    cases=cases,
                ),
            )

    out = dispatch(root, "cycle", calc, jobs())
    compressed(f / "context.json.gz", context)
    for name, attr in [
        ("windows", "slots"),
        ("operating", "history"),
        ("cycle", "paths"),
    ]:
        rows = [
            dict(row, key=k, code=context[k]["code"])
            for k, v in out.items()
            for row in v[attr]
        ]
        csv_rows(f / (name + ".csv"), rows)
