"""V2.9 附注勾稽与独立边界。只追加到新底稿，保留原始空格和冲突。"""

from decimal import Decimal
from itertools import product
from pathlib import Path

from . import value_recheck_tables as tables
from .data import atomic_json
from .research_work import read
from .value_intrinsic import history
from .value_note_calculation import GROUPS, NONOP
from .value_note_source import now
from .value_outlook import compute
from .value_outlook_inputs import amounts
from .value_recheck_tables import number


def extract(dest, focus, registry):
    for c, entry in focus.items():
        path = dest / "inputs" / (c + ".json")
        if path.exists():
            continue
        paper = read(Path(entry["evidence"]))
        m = registry[c]
        pages = Path(paper["document"]["text"]).read_text().split("\f")
        a = m["ap_page"]
        loc = m["locators"]
        selected = {a, a + 1, *(p for t in loc.values() for p, i in t.values())}
        facts = dict(
            code=c,
            pages={p: pages[p - 1] for p in selected},
            ap_page=a,
            locators=loc,
            total=[
                paper["cells"][k + "acct_payable"]["value"] for k in ("", "opening.")
            ],
            model_version="mt1.v2.9.0",
        )
        atomic_json(path, dict(facts=facts))
    compute(dest, list(focus), layers=(tables,))


def equal(a, b, label):
    if a != b:
        raise ValueError(f"{label}：{a} ≠ {b}")


def lease_roll(lines):
    def value(k):
        return number(lines[k]["raw"][-1])

    inferred = value("end") - value("start") + value("remove")
    if lines["add"]["raw"]:
        equal(inferred, value("add"), "原值变动")
    else:
        equal(inferred, 0, "原值增加栏为空，仅零残差可排除")
    equal(value("d0") + value("charge") - value("dminus"), value("d1"), "累计折旧")
    equal(value("charge"), number(lines["cashdep"]["raw"][0]), "现金流补充折旧")
    for k, g in (("0", "start"), ("1", "end")):
        equal(value(g) - value("d" + k), value("net" + k), "使用权净值")
    result = dict(
        gross_increase=float(inferred),
        deduction=float(value("remove")),
        depreciation=float(value("charge")),
        source_blank=not lines["add"]["raw"],
    )
    if "related" in lines:
        r = lines["related"]["raw"]
        result.update(
            related_increase=float(number(r[-2])),
            difference=float(inferred - number(r[-2])),
            interest_gap=float(value("interest") - number(r[2])),
        )
    if "finance" in lines:
        start, inc, dec, end = map(number, lines["finance"]["raw"])
        equal(start + inc - dec, end, "含一年内租赁变动")
        due, tail = ([number(s) for s in lines[k]["raw"]] for k in ("due", "lease"))
        equal([due[i] + tail[i] for i in (0, 1)], [end, start], "租赁期末期初")
    return result


def endpoints(split, lease):
    def choices(k):
        side = split[k]
        return sorted({side["project_min"], side["project_max"]})

    return product(choices("期初"), choices("期末"), lease)


def history_cases(paper, proof):
    vals = amounts(paper["cells"])
    if "start" in proof["lines"]:
        check = proof["lease_roll"] = lease_roll(proof["lines"])
        # 增加不等于新租；未辨明构成时只报两界，不取增减净额。
        leases = sorted({0, check["gross_increase"]})
    else:
        leases = [vals["rou_net"]]
    rows = []
    for opening, closing, lease in endpoints(proof["breakdown"], leases):
        args = {
            **vals,
            "opening.ap_project": opening,
            "ap_project": closing,
            "rou_net": lease,
        }
        h = history(
            {k: [args[n] for n in GROUPS[k]] for k in ("opening", "june", "h1", "da")},
            "h1",
        )
        rows.append(dict(open_project=opening, end_project=closing, **h))
    return rows


def claims(a, columns, j):
    """两期分别求总额，再与非流动净额加到期项交叉。短融从其他流动负债只取一次。"""

    def at(k):
        return columns[k][j]

    def amt(k):
        return Decimal(str(a[k]))

    equal(at("lease_all"), at("lease") + amt("lease_liab"), "租赁含到期")
    equal(at("lease_tail"), amt("lease_liab"), "租赁非流动")
    equal(abs(at("lease_due")), at("lease"), "租赁重分类")
    equal(at("short"), amt("st_borr"), "短借")
    equal(at("total"), amt("non_cur_liab_due_1y"), "一年内到期")
    due = at("loan") + at("lease")
    bank = amt("lt_borr") + at("loan")
    if "provision" in columns:
        equal(due + at("provision"), at("total"), "到期预计")
        equal(at("warranty") + at("other") - at("less"), at("balance"), "预计负债")
        equal(at("less"), at("provision"), "预计重分类")
        equal(at("secured") + at("unsecured"), bank, "长借分项")
        equal(bank, at("long"), "含到期长借")
        fixed, floating = (
            (columns["floating"][0], columns["last"][0])
            if j
            else (at("fixed"), columns["floating"][1])
        )
        equal(at("credit") + bank, fixed + floating, "固定/浮动带息借款")
        factoring = at("short") - at("credit") - at("discounted")
        equal(factoring, 0 if j else at("factoring"), "保理余额")
        equal(at("payable"), at("related"), "关联长期应付")
        equal(
            at("current"), at("vat") + at("guarantee") + at("residual"), "其他流动负债"
        )
        return dict(
            bank_loans=float(bank),
            due_provision=float(at("provision")),
            debt=float(bank + at("short") + at("lease_all")),
            outside_claim=float(at("payable")),
            factoring=float(factoring),
            discounted=float(at("discounted")),
        )
    equal(
        due + at("special_due") + at("sale_due") + at("bond_due"),
        at("total"),
        "到期融资",
    )
    equal(
        bank,
        at("guarantee") + at("credit") + (0 if j else at("mortgage")),
        "含到期长借",
    )
    equal(at("bond"), at("face") + at("bond_due"), "债券本息")
    equal(at("face"), amt("bond_payable"), "债券本金")
    equal(-at("bond_less"), at("bond_due"), "债券重分类")
    equal(-at("sale_less"), at("sale_due"), "售后租回重分类")
    equal(-at("special_less"), at("special_due"), "专项债重分类")
    financing = at("sale") + at("special")
    equal(financing, columns["financing"][0 if j else -1], "筹资变动长期应付")
    equal(
        financing + at("purchase") - at("special_due") - at("sale_due"),
        at("payable"),
        "长期应付",
    )
    cp = at("current") - at("vat")
    if j:
        equal(cp, 0, "期初短融空栏与其他流动负债差额")
    else:
        face, start, issued, interest, paid, end = columns["roll"]
        equal(start + issued + interest - paid, end, "债券变动")
        equal(end, at("bond"), "期末本息")
        equal(face, at("face"), "长期面值")
        equal(start, columns["bond"][1], "期初本息")
        equal(face - issued, columns["face"][1], "期初面值")
        equal(cp, at("cp"), "短融余额")
        principal, issued, interest, end = columns["cp_total"]
        equal(principal + interest, end, "短融本息")
        equal(cp, end, "短融变动")
        for index, target in ((-3, issued), (-2, interest), (-1, end)):
            equal(
                sum(columns[k][index] for k in ("cp1", "cp2", "cp3")),
                target,
                "三券合计",
            )
    debt = bank + at("short") + at("lease_all") + at("bond") + financing + cp
    equal(
        debt,
        at("total")
        + at("short")
        + amt("lt_borr")
        + amt("lease_liab")
        + amt("bond_payable")
        + at("payable")
        - at("purchase")
        + cp,
        "总额法与分段法",
    )
    return dict(
        bank_loans=float(bank),
        debt=float(debt),
        outside_claim=float(at("purchase")),
        financing=float(financing),
        bond_face=float(at("face")),
        bond_interest=float(at("bond_due")),
        commercial_paper=float(cp),
    )


def bridges(paper, proof):
    cols = {k: list(map(number, v["raw"])) for k, v in proof["lines"].items()}
    vals = amounts(paper["cells"])
    rows = []
    for j, prefix in enumerate(("", "opening.")):
        a = {k[len(prefix) :]: v for k, v in vals.items() if k.startswith(prefix)}

        def at(k):
            return cols[k][j]

        cash = at("cash")
        equal(cash, at("hand") + at("bank") + at("available"), "现金组成")
        equal(cash + at("restricted"), Decimal(str(a["money_cap"])), "受限差额")
        if not j:
            equal(cash, Decimal(str(a["c_cash_equ_end_period"])), "现金流量表")
        if "provision" in cols:
            equal(
                sum(at(k) for k in ("bills", "guarantees", "deposits", "restriction")),
                at("restricted"),
                "受限构成",
            )
        elif not j:
            equal(
                at("bills") + at("guarantees") + sum(cols["other"]),
                at("restricted"),
                "受限构成",
            )
            equal(at("structured"), Decimal(str(a["trad_asset"])), "结构性存款")
            equal(
                at("debt_capex"),
                Decimal(str(a["ap_project"])),
                "非现金购建同额，仅注释",
            )
        row = claims(a, cols, j)
        net = row["debt"] - float(cash)
        nonop = sum(a[k] for k in NONOP)
        bridge = nonop - net - a["minority_int"]
        rows.append(
            dict(
                row,
                period="20251231" if j else "20260630",
                net_debt=net,
                money=a["money_cap"],
                cash=float(cash),
                excluded_cash=float(at("restricted")),
                current_lease_included=float(at("lease")),
                nci=a["minority_int"],
                nonop=nonop,
                outside_bridge=a.get("oth_non_cur_fin_assets"),
                shares=a["shares"],
                excess_cash=None,
                excess_cash_bounds=[0, float(cash)],
                book_adjustment=bridge,
                if_outside_claim=bridge - row["outside_claim"],
            )
        )
    return rows


def reconcile(entry, paper, proof, review):
    if (
        entry["conditional_only"]
        or entry["included"]
        or entry["historical"] == entry["bridge"]
    ):
        raise ValueError("非单缺口补证对象")
    if "additional" in review:
        pages = Path(paper["document"]["text"]).read_text().split("\f")
        for k, (page, line) in review["additional"].items():
            row = pages[page - 1].splitlines()[line - 1]
            proof["lines"][k] = dict(
                table="股本" if k == "shares" else "筹资变动",
                page=page,
                line=line,
                evidence=row,
                raw=tables.MONEY.findall(row),
            )
        for j, prefix in enumerate(("", "opening.")):
            raw = proof["lines"]["shares"]["raw"][j]
            paper["cells"][prefix + "shares"] = dict(
                value=int(number(raw)),
                raw=raw,
                row="股份总数",
                table="股本",
                page=proof["lines"]["shares"]["page"],
                unit="股",
                column="期初" if j else "期末",
            )
    if entry["historical"]:
        both = proof["bridges"] = bridges(paper, proof)
        paper["bridge"] = both[0]
    else:
        cases = proof["cases"] = history_cases(paper, proof)
        if len(cases) == 1 and not paper["conflicts"]:
            h = cases[0]
            paper["history"] = dict(h, period="20260630")
            for key, val in (
                ("opening.ap_project", h["open_project"]),
                ("ap_project", h["end_project"]),
                ("rou_net", h["lease"]),
            ):
                paper["cells"][key] = dict(
                    value=val,
                    unit="元",
                    derived=True,
                    raw=None,
                    basis="期末原值+减少−期初原值；非空格置零"
                    if key == "rou_net"
                    else "应付账款性质分拆",
                    source="proof.lease_roll" if key == "rou_net" else "proof.ap_rows",
                )
    resolved = bool(paper["history"] and paper["bridge"])
    paper.update(
        proof=proof,
        review=review,
        parent=entry["evidence"],
        reviewed_at=now(),
        resolved=resolved,
    )
    return paper
