"""季报 CPU 切片：双栏取数；保留空栏、来源坐标和不一致。"""

import re
import unicodedata

if __package__:
    from .value_note_statements import (
        BS,
        PL,
        CF,
        FIELDS,
        GROUPS,
        TITLE,
        UNIT,
        FACTOR,
        LABELS,
        _number,
        _rows,
        _exclude,
    )

    LABELS = {k: v.copy() for k, v in LABELS.items()}

EXTRA = {
    BS: "资产总计 负债合计 负债和所有者权益总计 资本公积 未分配利润 其他综合收益 盈余公积 专项储备 应付股利",
    PL: "营业成本 税金及附加 销售费用 管理费用 研发费用 营业外收入 营业外支出",
    CF: "期初现金及现金等价物余额 现金及现金等价物净增加额 汇率变动对现金及现金等价物的影响 销售商品、提供劳务收到的现金 购买商品、接受劳务支付的现金 收回投资收到的现金 取得投资收益收到的现金 投资支付的现金 取得借款收到的现金 偿还债务支付的现金 分配股利、利润或偿付利息支付的现金",
}
for sheet, extra in EXTRA.items():
    LABELS[sheet].update(extra.split())
for activity in ("经营", "投资", "筹资"):
    LABELS[CF].update(
        activity + "活动" + k
        for k in ("现金流入小计", "现金流出小计", "产生的现金流量净额")
    )

ALIASES = {
    "长期应付款": "long_payable",
    "所有者权益合计": "equity",
    "固定资产": "fixed",
    "在建工程": "construction",
    "无形资产": "intangibles",
}


def field(table, name):
    return FIELDS[table].get(name, ALIASES.get(name, name))


def extract_pairs(text):
    text = re.sub("[⺀-⿕]", lambda m: unicodedata.normalize("NFKC", m[0]), text)
    lines = [
        (p, i, line)
        for p, page in enumerate(text.split("\f"), 1)
        for i, line in enumerate(page.splitlines(), 1)
        if line.strip() and not re.fullmatch(r"\s*\d+(?:\s*/\s*\d+)?\s*", line)
    ]
    titles = []
    for i, (_, _, s) in enumerate(lines):
        name = "".join(s.split())
        match = TITLE.fullmatch(name.replace("年初到报告期末", ""))
        if match:
            titles.append((i, match[1]))
    heads = {}
    notes = []
    pairs = []
    for j, (start, t) in enumerate(titles):
        if t not in FIELDS:
            continue
        end = titles[j + 1][0] if j + 1 < len(titles) else len(lines)
        part = lines[start:end]
        pos = next(
            (n for n, r in enumerate(part[:13]) if "项目" in "".join(r[2].split())),
            None,
        )
        if pos is None:
            if not any(k == t for _, k in titles[j + 1 :]):
                notes.append(t + "无项目列")
            continue
        head = part[: pos + 1]
        hdr = "".join("".join(s.split()) for _, _, s in head)
        unit = UNIT.search(hdr)
        period = (
            r"2026年0?9月30日.*(?:期末余额期初余额|2025年12月31日)"
            if t == BS
            else r"年初到报告期末.*本期发生额上期发生额|2026年前三季度.*2025年前三季度|2026年1[-—至]9月.*2025年1[-—至]9月"
        )
        heads[t] = head
        if (
            t == BS
            and re.search("2026年第?三季度报告", "".join(text.split())[:450])
            and "期末余额期初余额" in hdr
        ):
            period = "期末余额期初余额"
        if (
            not unit
            or not re.search(period, hdr)
            or re.search("币种[:：](?!人民币)", hdr)
        ):
            notes.append(t + "期间/单位待核")
            continue
        data = [
            (p, s)
            for p, i, s in part[pos + 1 :]
            if "第三季度报告" not in "".join(s.split())
        ]
        for label, page, evidence, values in _rows(data, t, False):
            # 跨页时分别标出前半行及金额行。
            loc = [
                (p, i)
                for p, i, s in part
                if abs(p - page) <= 1 and s in evidence.splitlines()
            ]
            pairs.append((t, page, loc, label, values, unit[1], evidence))
    return heads, pairs, notes


def audit(cells):
    amounts = {r["row"]: _number(r["raw"]) for r in cells.values() if r["raw"] != ""}
    checks = {}

    def total(name, plus, minus=()):
        fields = [name, *plus, *minus]
        if all(amounts.get(k) is not None for k in fields):
            checks[name] = str(
                amounts[name]
                - sum(amounts[k] for k in plus)
                + sum(amounts[k] for k in minus)
            )

    total("资产总计", ["流动资产合计", "非流动资产合计"])
    total("负债合计", ["流动负债合计", "非流动负债合计"])
    total("负债和所有者权益总计", ["负债合计", "所有者权益合计"])
    total("净利润", ["利润总额"], ["所得税费用"])
    if "净利润" in checks:
        checks["税前减税"] = checks.pop("净利润")
    total(
        "期末现金及现金等价物余额",
        ["期初现金及现金等价物余额", "现金及现金等价物净增加额"],
    )
    for act in ("经营", "投资", "筹资"):
        total(
            act + "活动产生的现金流量净额",
            [act + "活动现金流入小计"],
            [act + "活动现金流出小计"],
        )
    total(
        "现金及现金等价物净增加额",
        [a + "活动产生的现金流量净额" for a in ("经营", "投资", "筹资")]
        + ["汇率变动对现金及现金等价物的影响"],
    )
    for name, parts in GROUPS.items():
        cols = [c for c in parts.split() if amounts.get(c) is not None]
        if cols:
            cost = ["营业总成本"] if name == "营业利润" else []
            total(name, [c for c in cols if c not in cost], cost)
    if (
        amounts.get("资产总计") is not None
        and amounts.get("负债合计") is not None
        and amounts.get("所有者权益合计") is not None
    ):
        checks["资产负债恒等"] = str(
            amounts["资产总计"] - amounts["负债合计"] - amounts["所有者权益合计"]
        )
    return checks


def calculate(job, flow, perpetuity):
    text = job["text"]
    if "manual" in job:
        heads = job["headers"]
        pairs = [
            (
                {"BS": BS, "PL": PL, "CF": CF}[r["table"]],
                int(r["page"]),
                [(int(r["page"]), int(r["line"]))],
                r["row"],
                [r["current"], r["prior"]],
                "元",
                r["row"] + " | " + r["current"] + " | " + r["prior"],
            )
            for r in job["manual"]
        ]
        notes = []
    else:
        heads, pairs, notes = extract_pairs(text)
    out = dict(
        code=job["code"],
        source=job["doc"],
        headers=heads,
        notes=notes,
        currency="CNY",
        scope="合并",
        checks={},
    )
    for n, side in enumerate(("cells", "prior")):
        cells = {}
        for t in FIELDS:
            found = {}
            for tab, page, loc, label, values, unit, evidence in pairs:
                if tab != t:
                    continue
                u = "元/股" if "每股" in label else unit
                raw = values[n]
                val = _number(raw)
                column = (
                    ("20260930", "20251231")
                    if t == BS
                    else ("20260101-20260930", "20250101-20250930")
                )[n]
                cell = dict(
                    table=t,
                    page=page,
                    lines=loc,
                    row=label,
                    column=column,
                    unit=u,
                    raw=raw,
                    value=float(val * FACTOR[u]) if val is not None else None,
                    evidence=evidence,
                )
                if label in found and found[label]["value"] != cell["value"]:
                    found[label].setdefault("alternatives", []).append(cell)
                    notes.append(side + label + "同名冲突")
                else:
                    found[label] = cell
            _exclude(t, found)
            cells.update({field(t, k): v for k, v in found.items()})
        out[side] = cells
        out["checks"][side] = audit(cells)
    out["restatement"] = [
        (p, i, s)
        for p, page in enumerate(text.split("\f"), 1)
        for i, s in enumerate(page.splitlines(), 1)
        if re.search(
            "调整后|同一控制下企业合并|追溯调整原因|差错更正|重述原因",
            "".join(s.split()),
        )
    ][:15]
    out["summary_lines"] = [
        (p, i, s)
        for p, page in enumerate(text.split("\f")[:3], 1)
        for i, s in enumerate(page.splitlines(), 1)
        if s.strip()
    ]
    return out
