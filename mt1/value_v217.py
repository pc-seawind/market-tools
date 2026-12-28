"""V2.17 仅由原研究读件生成独立的现金桥、跨周期和资产对照。"""

import argparse
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from . import value_v217_worker as worker
from .data import atomic_json
from .research_work import read, lock
from .value_v216 import dispatch, TC, ZJ
from .value_v213 import table
from .value_range_report import csv_rows
from .value_note_source import now
from .value_v213_forward import snapshot

VERSION = "mt1.v2.17.0"
FIELDS = {
    "sales": "revenue",
    "cfo": "n_cashflow_act",
    "capex": "c_pay_acq_const_fiolta",
    "net": "n_income_attr_p",
}
MONEY = r"(-?[\d,]+\.\d{2})(?!\d)"


def lease_lines(text):
    # 只提合并当期明确列，单列上期、同名多表与跨页不猜。
    matches = defaultdict(list)
    for page, body in enumerate(text.split("\f"), 1):
        lines = body.splitlines()
        for i, line in enumerate(lines):
            if "租" not in line or "." not in line:
                continue
            s = line.strip()
            financing = any(
                "支付的其他与筹资活动有关的现金" in x.replace(" ", "")
                for x in lines[max(0, i - 6) : i]
            )
            for name, pattern in [
                ("outflow", "与租赁相关的(?:总现金流出|现金流出总额)"),
                ("financing", "(?:支付租金|租赁费|支付租赁款)"),
            ]:
                match = re.match(pattern + r"[:：]?\s*" + MONEY, s)
                if not match or (
                    name == "financing"
                    and (not financing or len(re.findall(MONEY, line)) != 2)
                ):
                    continue
                matches[name].append(
                    dict(
                        value=match[1].replace(",", ""),
                        page=page,
                        line=i + 1,
                        raw=line,
                        unit="元",
                    )
                )
    return {k: v[0] for k, v in matches.items() if len(v) == 1}


def financial(old):
    for row in table(old / "annex/financial.csv"):
        c = row["code"]
        f = read(old / "finance/inputs" / f"{c}.json")["facts"]
        doc = Path(row["h1"]).stem
        text = f["texts"][doc]
        q = f["q"]
        if not q:
            bridge = "季报缺列"
        elif row["opening_changes"] != "{}" or "同一控制下企业合并" in f["texts"].get(
            row["doc"], ""
        )[:2500].replace(" ", ""):
            bridge = "期初变化或追溯，暂不拼期"
        else:
            bridge = "同口径倒挤"
        info = {
            k: row[k]
            for k in [
                "code",
                "name",
                "current",
                "stage",
                "h1",
                "h1_seen",
                "url",
                "ann",
                "seen",
                "ap_closed",
                "gap",
                "next",
                "conflict",
                "protected",
            ]
        }
        info.update(bridge=bridge, scope="2026合并，人民币元")
        yield (
            "f-" + c,
            dict(
                type="f",
                ticker=c,
                info=info,
                h1={k: f["h"].get(v) for k, v in FIELDS.items()},
                m9={k: q["cells"].get(v) for k, v in FIELDS.items()} if q else {},
                leases=lease_lines(text),
            ),
        )


def jobs(old, session):
    yield from financial(old)
    for p in sorted((old / "cycle/inputs").glob("*.json")):
        job = read(p)["facts"]
        cases = []
        for z in job["cases"]:
            flows = z.get("base", {}).get("flows")
            cases.append(
                dict(
                    slot=z["slot"],
                    status=z["status"],
                    tests={
                        k: v
                        for k, v in z.get("tests", {}).items()
                        if k in ("基档", "联合")
                    },
                    last=flows[-1] if flows else None,
                )
            )
        yield (
            "c-" + p.stem,
            dict(
                type="c",
                ticker=z["row"]["code"],
                cases=cases,
                periods={k: v for k, v in job["periods"].items() if k.endswith("1231")},
                comparable=job["comparable"],
                price=job["price"],
                shares=job["shares"],
                source=str(p),
            ),
        )
    base = table(Path(__file__).resolve().parents[1] / "docs/value-v216/four.csv")
    for c in (TC, ZJ):
        lot = read(old / "cycle/inputs" / f"{c}.json")["facts"]
        delta = Decimal(0)
        if c == TC:

            def net(px):
                gross = Decimal(str(px)) * 123321299
                return gross - max(0, gross - Decimal("231541202.80")) * Decimal("0.25")

            delta = net(session["closes"]["601577.SH"]) - net("10.24")
        yield (
            "a-" + c,
            dict(
                type="a",
                ticker=c,
                shares=lot["shares"],
                market_delta=str(delta),
                close=session["closes"][c],
                advance=[0, 9500000] if c == ZJ else [0],
                conditions=[r for r in base if r["code"] == c],
            ),
        )


def run(root, old, parent):
    dest = root / "forward"
    with lock(root, blocking=False):
        if (root / "receipt.json").exists():
            return read(root / "receipt.json")
        view = read(parent / "forward/reader/published.json")
        intake = dest / "intake.json"
        if not intake.exists():
            atomic_json(intake, snapshot(view, dest))
        q = read(dest / "sessions/2026-12-28.json")
        result = dispatch(
            root, "items", worker, jobs(old, q["session"]), version=VERSION
        )
        annex = root / "annex"
        annex.mkdir(exist_ok=True)
        finance = [x["row"] for x in result.values() if "row" in x]
        csv_rows(annex / "cash.csv", finance)
        for key in ("stats", "paths", "exit"):
            csv_rows(
                annex / (key + ".csv"),
                [
                    dict(code=x["ticker"], profile=k[2:], **r)
                    for k, x in result.items()
                    for r in x.get(key, [])
                ],
            )
        receipt = dict(
            version=VERSION,
            computed_at=now(),
            devices=Counter(x["host"] for x in result.values()),
            cash=Counter(r["bridge"] for r in finance),
            session=q["seen"],
            bank=q["session"]["closes"]["601577.SH"],
            parent=str(parent / "forward/reader/published.json"),
            financial_source=str(old / "annex/financial.csv"),
            new_requests=0,
            not_published=True,
        )
        atomic_json(root / "receipt.json", receipt)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    a = parser.parse_args()
    print(run(a.root, a.root.parent / "value-82e7", a.root.parent / "value-82e7-r2"))
