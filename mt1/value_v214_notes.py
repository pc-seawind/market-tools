"""按合并附注双列读数，合计只做对账。与原研究工作底稿分开。"""

import re
from decimal import Decimal

if __package__:
    from .value_note_tables import _label, _rows, _table, AMOUNT

VERSION = "mt1.v2.14.0"


def nature(label):
    if label == "合计":
        return "合计"
    if re.search("其他|其它|暂估|年以|账龄|其中", label):
        return "待拆"
    if re.fullmatch(
        r"(?:应付|购买)?(?:工程|设备|固定资产|基建|长期资产)(?:(?:款)?[及和、]?(?:工程|设备))?(?:采购|购置)?款?",
        label,
    ):
        return "购建"
    if re.fullmatch(
        r"(?:应付|购买)?(?:材料|货款|材料采购|采购货款|商品|采购|商品采购|服务|劳务|加工|运输|运费|运维|商品及接受劳务|货款及委外加工)(?:款|费)?",
        label,
    ):
        return "采购服务"
    return "待拆"


def reconcile(items, reported):
    sums = {}
    for period, prefix in (("20260630", ""), ("20251231", "opening.")):
        total = [r for r in items if r["kind"] == "合计"]
        parts = [r for r in items if r["kind"] != "合计"]
        reasons = []
        if (
            len(total) != 1
            or not parts
            or any(r["pair"].get(prefix, {}).get("value") is None for r in items)
        ):
            sums[period] = dict(reasons=["缺列或缺唯一合计"])
            continue

        def amount(r):
            return Decimal(str(r["pair"][prefix]["value"]))

        book = reported.get(prefix + "acct_payable", {}).get("value")
        overall = amount(total[0])
        residual = overall - sum(map(amount, parts))
        if residual or book is None or Decimal(str(book)) != overall:
            reasons.append("应付分项、附注与合并表未闭合")
        if any(r["kind"] == "待拆" for r in parts):
            reasons.append("账龄、租赁、混合或未分性")
        sums[period] = dict(
            total=str(overall),
            balance=book,
            residual=str(residual),
            reasons=reasons,
            explicit={
                k: str(sum(amount(r) for r in parts if r["kind"] == k))
                for k in {r["kind"] for r in parts}
            },
        )
    return sums


def calculate(job, flow, perpetuity):
    rows = list(_rows(job["text"]))
    tables = {}
    for name in (
        "应付账款列示",
        "一年内到期的非流动负债",
        "长期应付款",
        "按款项性质列示长期应付款",
        "租赁负债",
    ):
        tab = _table(
            rows, name, r"项目.*(?:期末|期初).*余额|2026年6月30日2025年12月31日", "合计"
        )
        if not tab:
            continue
        items = []
        for r in tab.rows:
            if not AMOUNT.search(r.text):
                continue
            label = _label(r)
            items.append(
                dict(
                    page=r.page,
                    line=r.line,
                    raw=r.text,
                    label=label,
                    kind=nature(label) if name == "应付账款列示" else "原行",
                    pair=tab.pair(r, label),
                )
            )
        tables[name] = dict(header=tab.head, unit=tab.unit, items=items)
    ap = tables.get("应付账款列示", {}).get("items", [])
    signed = reconcile(ap, job["reported"])
    # 保留发生额表的两侧原行和上方表头，绝不把累计折旧或上期发生额当原值新增或期初。
    locators = {}
    for i, r in enumerate(rows):
        if re.search(
            "新租|租赁变更|新增租赁|租入|使用权资产折旧|固定资产折旧|无形资产摊销|长期待摊费用摊销|受限货币|不属于现金|长期应付款.含一年|融资租赁款|未确认融资费用|应付设备款|工程设备款",
            r.label,
        ):
            for line in rows[max(0, i - 2) : i + 2]:
                locators[f"{line.page}:{line.line}"] = line.text
    return dict(
        code=job["code"],
        document=job["doc"],
        scope="合并项目注释",
        periods=signed,
        classified=all(not s["reasons"] for s in signed.values()),
        tables=tables,
        leads=locators,
    )
