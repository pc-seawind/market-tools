"""七家新增账面桥的独立资本成本切片。只列六月存量条件，不补每股或改观察起点。"""

from statistics import median

from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_joint_evidence import windows
from .value_joint_model import weighted
from .value_panel_inputs import comparison, slope
from .value_outlook import compute
from .value_range_report import csv_rows
from .value_note_source import now
from .value_v211_coverage import VERSION


def calculate(job, flow, perpetuity):
    c = job["code"]
    risk = job["risk"]
    # 同业只用权益β。无同口径九月D/E及税，不把权益β当作资产β。
    sample = comparison(risk, job["sw"], c, {})
    data = windows(risk, job["early"], c, sample)
    d = job["debt"]
    kd = job["interest"] * 4 / (job["opening_debt"] + d)
    rate = job["tax"] / job["pretax"]
    macro = job["rates"]

    def cost(beta, credit=kd, shield=rate):
        if beta is None:
            return dict(reason="原窗无足量可比样本")
        return weighted(macro, beta, d, job["market"], credit, shield)

    for k, r in data.items():
        r.update(
            issuer=cost(r["beta"]),
            industry=cost(r["median"]),
            missing=[p["code"] for p in sample["peers"] if p["code"] not in r["peers"]],
        )
    own = median(z["beta"] for z in data.values())
    peers = [z["median"] for z in data.values() if z["median"] is not None]
    tests = dict(
        issuer=cost(own),
        industry=cost(median(peers) if len(peers) == 3 else None),
        unit_beta=cost(1),
        no_shield=cost(own, shield=0),
        aaa=cost(own, credit=macro["aaa"]),
    )
    return dict(
        code=c,
        sample=sample,
        windows=data,
        tests=tests,
        net_debt=d - job["cash"],
        equity_beta_only=True,
    )


def batch(study):

    v = read(study / "published.json")
    if v["version"] != VERSION:
        raise ValueError("仅续接 V2.11")
    folder = study / "added-cost"
    receipt = folder / "receipt.json"
    with lock(folder, blocking=False):
        if receipt.exists():
            return read(receipt)
        raw = read(Path(v["source"]) / "evidence.json")
        codes = v["v211"]["bridges"]
        series = {k: read(Path(v[k])) for k in ("risk", "early")}
        for c in codes:
            out = folder / "inputs" / (c + ".json")
            if out.exists():
                continue
            ref = study / "coverage" / out.name
            x = read(ref)
            cells = x["cells"]
            periods = x["increment"]["periods"]
            end = periods["20260630"]
            sw = raw[c]["sw"]
            tickers = {c, *sw["peer_codes"]}
            streams = {
                k: dict(
                    days=s["days"],
                    samples={
                        t: s["samples"][t] for t in sorted(tickers) if t in s["samples"]
                    },
                )
                for k, s in series.items()
            }
            atomic_json(
                out,
                dict(
                    facts=dict(
                        code=c,
                        model_version=VERSION,
                        sw=sw,
                        market=raw[c]["current"]["total_mv"] * 10000,
                        rates=v["macro"]["rates"],
                        cash=float(end["cash"]),
                        debt=float(end["book"]["debt"]),
                        opening_debt=float(periods["20251231"]["book"]["debt"]),
                        interest=cells["fin_exp_int_exp"]["value"],
                        tax=cells["income_tax"]["value"],
                        pretax=cells["total_profit"]["value"],
                        **streams,
                    ),
                    source=str(ref),
                    quote=raw[c]["current"],
                    market_source=v["source"],
                ),
            )
        compute(
            folder,
            codes,
            extension=slope,
            layers=(comparison, windows, weighted, calculate),
        )
        rows = []
        for c in codes:
            z = read(folder / "results" / (c + ".json"))
            q = z["tests"]["issuer"]
            rows.append(
                dict(
                    code=c,
                    industry=z["sample"]["industry"],
                    net=z["net_debt"],
                    beta=q["beta"],
                    weight=q["debt_weight"],
                    tax=q["shield"],
                    kd=q["kd"],
                    **{k + "_wacc": t.get("wacc") for k, t in z["tests"].items()},
                    host=z["host"],
                )
            )
        csv_rows(folder / "summary.csv", rows)
        result = dict(
            version=VERSION,
            codes=codes,
            source_at=v["published_at"],
            published_at=now(),
            macro=v["macro"],
            series=[v["early"], v["risk"]],
            basis="六月合并账面债与12/25市值；H1利息年化/两端平均债。仅历史风险条件，无每股与新增观察。",
        )
        atomic_json(receipt, result)
        return result


if __name__ == "__main__":
    import sys

    print(batch(Path(sys.argv[1])))
