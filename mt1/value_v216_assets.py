"""历史成交、承接主体与集团权益，不把条件替换成现金事实。"""

from .research_work import read
from .data import atomic_json
from .value_v213 import table
from .value_v214_annex import compressed, excerpts
from .value_range_report import csv_rows
from .value_v214_projection import archived
from .value_note_source import now
from .value_v216 import dispatch, TC, ZJ
from . import value_v216_exit as calc


def assets(root, data):
    f = root / "annex"
    prior = data / "value-a0d6"
    buyer = data / "value-v216-intake-x3AFWLiP/bank/documents/1225522446.json"
    lots = archived(data / "value-9101-r2/annex", "lots-evidence")
    index = read(root / "finance/assets-index.json")
    src = {v["doc"]: v for row in index.values() for v in row.values() if v.get("text")}
    earlier = read(prior / "exit/proof.json")
    for code in (TC, ZJ):
        for docs in (earlier[code], lots[code]["sources"]):
            for key, v in docs.items():
                src[key] = v["source"]
                index[code].setdefault(key, {}).update(v["source"])
    src["1225522446"] = read(buyer)
    spans = {
        "1225522446": "37:9-31 69:76-81 111:24-34 131:10-12 144:20-54",
        "1225350968": "1:10-31 2:1-27",
        "1225382488": "1:9-31 2:1-10",
        "1225489506": "16:32-45 79:9-44 80:3-11 85:26-32 107:47-57",
        "1225516247": "64:43-56 65:6-11 71:18-26 87:6-22 89:38-45 90:8-32 104:31-41 105:24-30",
        "1225628128": "1:15-37 2:5-30",
        "1225628126": "3:11-18 4:18-31 5:13-20",
        "1225713350": "1:12-25",
    }
    proof = excerpts(
        src, [k + ":" + part for k, r in spans.items() for part in r.split()]
    )
    bank = calc.settlement(471458, 215197800, 114000000, 177000000, 76000000)
    bank.update(
        cash_increase_k=1550000,
        reg_increase=821105048,
        opening_shares=1123689091,
        after_shares=1944794139,
        other_left=120000000,
        held_bank=1748794139,
        parent_increase_k=2021459,
        parent_minus_notes_k=2021459 - 1550000 - 471458,
        capital_reserve_k=275003 + 303161,
        seller_delivery="20260618",
        seller_receipt="20260622",
        buyer_transfer_note="20260630",
        buyer_increase_note="20260602",
        source="1225522446:144:20-54;1225382488:2:1-10;1225350968:2:1-27",
    )
    chain = dict(
        holder="上海紫江创业投资有限公司",
        issuer="中航民用航空电子有限公司",
        pct=15,
        invested=675000000,
        carry=827700000,
        direct="0.7475",
        indirect="0.2416",
        minority="0.0109",
        receivable="365390000",
        subsidiary_nci="9742975.54",
        nci_9m_group="257033277.93",
        actual_paid=None,
        unit="人民币元，pct按百分数，其余股比为比例",
        source="20250926交流p2；1225516247 p65/87/89/90/104/105",
    )
    atomic_json(
        f / "parties.json",
        dict(
            settlement=bank,
            chain=chain,
            registered_at=now(),
            sources={k: src[k] for k in spans},
            lines=proof,
        ),
    )
    compressed(
        f / "asset-sources.json.gz",
        dict(index=index, proof={c: earlier[c] for c in (TC, ZJ)}, lots=lots),
    )
    rows = table(prior / "annex/exit.csv")

    def jobs():
        for p in sorted((prior / "exit/inputs").glob("*.json")):
            key = p.stem
            c, period, method = key.split("-")
            base = [
                dict(r, line=i)
                for i, r in enumerate(rows, 2)
                if (r["code"], r["period"], r["method"]) == (c, period, method)
            ]
            yield (
                key,
                dict(
                    lot=read(p)["facts"]["lot"],
                    rows=base,
                    settlement=bank if c == TC else None,
                    chain=chain,
                ),
            )

    result = dispatch(root, "assets", calc, jobs())
    csv_rows(f / "exit.csv", [r for v in result.values() for r in v["rows"]])


def joint(root, data):
    from . import value_v216_joint

    f = root / "annex"
    rows = [dict(x, index=i) for i, x in enumerate(table(f / "exit.csv"), 2)]

    def jobs():
        for c in (TC, ZJ):
            facts = read(root / f"cycle/inputs/{c}.json")["facts"]
            shifts = {
                r["scenario"]: r["change"]
                for r in read(root / f"cycle/results/{c}.json")["paths"]
            }
            for z in facts["cases"]:
                selected = [
                    r
                    for r in rows
                    if r["code"] == c and r["period"] + r["method"] == z["slot"]
                ]
                yield (
                    c + "-" + z["slot"],
                    dict(
                        tests=z["tests"],
                        last=z["base"]["flows"][-1],
                        shares=facts["shares"],
                        shifts=shifts,
                        rows=selected,
                    ),
                )

    result = dispatch(root, "joint", value_v216_joint, jobs())
    csv_rows(f / "joint.csv", [r for v in result.values() for r in v["rows"]])
