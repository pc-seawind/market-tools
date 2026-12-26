"""V2.10 原件定位、两端勾稽与历史条件。H1旧层只读。"""

from decimal import Decimal
from pathlib import Path

from . import value_range_tables, value_recheck_tables
from .data import atomic_json
from .research_work import read
from .value_intrinsic import history
from .value_note_calculation import GROUPS, CORE
from .value_note_source import now
from .value_outlook import compute
from .value_outlook_inputs import amounts
from .value_recheck_evidence import endpoints, equal
from .value_recheck_tables import number

VERSION = "mt1.v2.10.0"
# 页行来自人工读表，不写入假定金额。工程采购仅在相应生产企业合并口径单列且排除承包业务后拆。
LOCATIONS = {
    "000677.SZ": dict(
        no_contract=(23, 8),
        production=(51, 29),
        project=(95, 47),
        equipment=(95, 49),
        start=(96, 40),
        increase=(96, 41),
        remove=(96, 44),
        end=(96, 47),
        d0=(96, 49),
        charge=(96, 51),
        d1=(96, 58),
        net1=(97, 14),
        net0=(97, 15),
        segment=(13, 23),
        owner=(52, 9),
    ),
    "603015.SH": dict(
        no_contract=(35, 19),
        production=(12, 9),
        decoration=(116, 43),
        construction=(112, 43),
        rent=(113, 44),
        fx=(113, 45),
        segment=(129, 9),
    ),
    "000856.SZ": dict(epc=(9, 38), repair=(9, 40)),
    "000682.SZ": dict(
        start=(111, 14), increase=(111, 15), remove=(111, 16), end=(111, 17)
    ),
    "603383.SH": dict(
        income=(111, 23),
        other=(111, 24),
        total=(111, 25),
        finance=(36, 5),
        blank=(36, 6),
    ),
    "000680.SZ": dict(segment=(21, 30)),
    "000729.SZ": dict(segment=(17, 57)),
    "688041.SH": dict(segment=(129, 11)),
    "002139.SZ": dict(segment=(23, 5)),
    "300620.SZ": dict(segment=(20, 52)),
    "300298.SZ": dict(segment=(172, 55)),
}


def extract(dest, rows, model):
    prior = read(model / "manifest.json")["stages"]
    todo = []
    for r in rows:
        c = r["code"]
        if r["conditional_only"]:
            continue
        todo.append(c)
        target = dest / "inputs" / (c + ".json")
        if target.exists():
            continue
        cells = read(Path(r["evidence"]))["cells"]
        old = str(model / "notes" / target.name) if prior.get(c) == "历史条件" else None
        loc = LOCATIONS.get(c, {})
        headers = r["ap_locator"]
        pages = Path(r["text"]).read_text().split("\f")
        selected = {n for p in headers for n in (p, p + 1)} if not old else set()
        selected.update(p for p, i in loc.values())
        # 缺项目的附注和合并表相邻行，供跨页复核；不从其他应付款猜本表。
        for k in (
            "rou_accrued",
            "rou_additions",
            "fin_exp_int_inc",
            "income_tax",
            "supplement_cfo",
        ):
            if k in cells and cells[k].get("page"):
                selected.add(cells[k]["page"])
        facts = dict(
            code=c,
            model_version=VERSION,
            loc=loc,
            prior=old,
            header=headers,
            own="no_contract" in loc,
            pages={p: pages[p - 1] for p in selected},
            total=[cells[p + "acct_payable"]["value"] for p in ("", "opening.")],
        )
        atomic_json(target, dict(facts=facts))
    compute(dest, todo, layers=(value_recheck_tables, value_range_tables))


def new_lease(lines, vals):
    def last(k):
        return number(lines[k]["raw"][-1])

    if lines["increase"]["raw"] or lines["remove"]["raw"]:
        raise ValueError("增加/减少有金额，不能排除")
    equal(last("start"), last("end"), "两期原值")
    equal(last("d0") + last("charge"), last("d1"), "累计折旧")
    equal(last("charge"), Decimal(str(vals["use_right_asset_dep"])), "现金附表")
    for i, key in enumerate(("start", "end")):
        equal(last(key) - last(f"d{i}"), last(f"net{i}"), "使用权净值")
    return "原值增减栏均空、首尾相等；两期净额和累计折旧仅计提且与现金附表相符，按披露无新增；不排除表外净列"


def reconcile(p, proof, lease_choices=None):
    lines = proof["lines"]
    vals = amounts(p["cells"])
    resolved = []
    if "d0" in lines:
        resolved.append(new_lease(lines, vals))
        vals["rou_net"] = 0
    if "rent" in lines:
        rent = number(lines["rent"]["raw"][-1])
        equal(
            rent + number(lines["fx"]["raw"][-1]),
            Decimal(str(vals["rou_additions"])),
            "新增租入与汇兑",
        )
        equal(rent, Decimal(str(vals["rou_net"])), "净新增租入")
        resolved.append("租入与汇兑勾平，汇兑和处置不算新增")
    if "blank" in lines:

        def at(k):
            return number(lines[k]["raw"][0])

        equal(at("income") + at("other"), at("total"), "财务费用分项")
        equal(at("total"), at("finance"), "合并财务费用")
        resolved.append(
            "p111利息收入和手续费及其他已勾平p36；其他未细分，合并利息费用仍空，不能用母公司利息或零填"
        )
    if "epc" in lines:
        resolved.append("p9土建安装及检修是主营业务，工程、设备和租赁需区分履约和自建")
    if "no_contract" in lines:
        resolved.append(
            "按生产企业单列工程/设备与材料、费用拆分；无承包披露。属购建口径判断，若含日常检修或履约款须重分"
        )
    if "start" in lines and "d0" not in lines:
        resolved.append("使用权原值滚动未区分新租/变更；固定折旧与现金附表差异须归因")
    if lease_choices is not None:
        vals["rou_net"] = lease_choices[0]
    split = proof.get("breakdown")
    gaps = [
        k for k in CORE if k not in vals and (not split or not k.endswith("ap_project"))
    ]
    if lease_choices and len(lease_choices) > 1:
        gaps.append("租赁增加额未拆新增和变更")
    gaps.extend(p["conflicts"])
    if "gap" in proof:
        gaps.append(proof["gap"])
    if (
        vals["total_profit"] <= 0
        or not 0 <= vals["income_tax"] / vals["total_profit"] < 1
    ):
        gaps.append("税前或税盾不适用")
    if split and any(s["unknown"] for s in split.values()):
        gaps.append("账龄/混合/未明款项，须两期采购与资本化合同")
    if p["differences"]:
        gaps.extend(p["differences"])
    cases = []
    if (
        split
        and not (set(CORE) - vals.keys() - {"ap_project", "opening.ap_project"})
        and not p["differences"]
        and not any("其他款性质未明" not in s for s in p["conflicts"])
        and "税前或税盾不适用" not in gaps
    ):
        # 仅历史函数是仿射的；初、末分别选择，任何未明都阻止确认为实绩。
        for o, e, rent_choice in endpoints(split, lease_choices or [vals["rou_net"]]):
            args = dict(
                vals, ap_project=e, rou_net=rent_choice, **{"opening.ap_project": o}
            )
            h = history(
                {
                    k: [args[v] for v in GROUPS[k]]
                    for k in ("h1", "da", "opening", "june")
                },
                "h1",
            )
            cases.append(dict(h, open_project=o, end_project=e))
    return dict(
        cases=cases,
        history=cases[0] if len(cases) == 1 and not gaps else None,
        resolved=resolved,
        gaps=gaps,
    )


def review(dest, r):
    path = dest / "notes" / (r["code"] + ".json")
    if path.exists():
        return read(path)
    paper = read(Path(r["evidence"]))
    base = dict(
        code=r["code"],
        document=paper["document"],
        source=r["evidence"],
        bridge=paper["bridge"],
        cells=paper["cells"],
        prior_gaps=r["gaps"],
        currency=paper["currency"],
        unit=paper["unit"],
        scope=paper["scope"],
        period=paper["period"],
        opening_period=paper["opening_period"],
        reviewed_at=now(),
    )
    if r["conditional_only"]:
        row = dict(
            base,
            protected=True,
            cases=[],
            history=None,
            resolved=["保留原条件历史，不重算"],
            gaps=r["gaps"],
        )
    else:
        proof = read(dest / "extract/results" / path.name)
        if proof.get("prior"):
            old = read(Path(proof["prior"]))
            out = dict(
                history=None,
                cases=old["proof"]["cases"],
                gaps=[old["review"]["needs"]],
                resolved=[old["review"]["review"]],
            )
            proof.update({k: old["proof"][k] for k in ("breakdown", "ap_rows")})
        else:
            out = reconcile(paper, proof)
        row = dict(base, proof=proof, protected=False, **out)
        if out["history"]:
            for prefix, end in [("opening.", "期初"), ("", "期末")]:
                row["cells"][prefix + "ap_project"] = dict(
                    table="应付账款列示",
                    row="购建列和",
                    unit="元",
                    column=end,
                    value=proof["breakdown"][end]["project_min"],
                    components=proof["ap_rows"],
                )
    atomic_json(path, row)
    return row
