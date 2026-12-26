"""V2.9 补证 CPU 片：只处理圈定的合并附注，不读取公司库或重算原件。"""

from decimal import Decimal
import re

MONEY = re.compile(r"(?<![\d.])-?\d[\d,]*\.\d{2}(?!\d)")
AP_KIND = {
    "经营": {
        "应付存货采购款",
        "应付费用性质款项",
        "货款",
        "应付货款",
        "应付服务费",
        "材料款",
        "应付采购款",
    },
    "长期": {
        "应付长期资产购置款",
        "应付工程款",
        "应付工程设备款",
        "工程设备款",
        "应付工程及设备款",
        "工程和设备款",
    },
    "未明": {"其他", "应付其他"},
    "合计": {"合计"},
}


def number(s):
    return Decimal(s.replace(",", ""))


def kind(label):
    for label_type, names in AP_KIND.items():
        if label in names:
            return label_type
    if re.fullmatch(r"\d+(?:至\d+)?年(?:以内|以上)?(?:（含\d+年）)?", label):
        return "账龄"
    raise ValueError("未分类的应付账款行：" + label)


def payable(pages, start):
    # 页序只供寻址。到合计即停，不能吃进下一张“其他应付款”。
    header = False
    rows = []
    for page in (start, start + 1):
        for i, line in enumerate(pages[str(page)].splitlines(), 1):
            label = "".join(line.split())
            if not header:
                if (
                    page == start
                    and label.endswith("应付账款列示")
                    and "其他应付款" not in label
                ):
                    header = True
                continue
            if "其他应付款" in label:
                raise ValueError("应付表未闭合")
            raw = MONEY.findall(line)
            if not raw:
                if any(label in names for names in AP_KIND.values()):
                    raise ValueError("应付金额空列：" + label)
                continue
            if len(raw) != 2:
                raise ValueError("应付两列不全：" + line)
            name = label.split(raw[0])[0]
            k = kind(name)
            rows.append(
                dict(page=page, line=i, row=name, kind=k, raw=raw, evidence=line)
            )
            if k == "合计":
                return rows
    raise ValueError("缺应付账款列示或合计")


def ap_split(rows, total, material):
    """已证实的逾期材料只约束期末，不由账龄推断两端性质。"""
    split = {}
    for j, end in enumerate(("期末", "期初")):
        parts = {k: Decimal(0) for k in (*AP_KIND, "账龄")}
        for r in rows:
            parts[r["kind"]] += number(r["raw"][j])
        amount = Decimal(str(total[j]))
        if parts.pop("合计") != amount or sum(parts.values()) != amount:
            raise ValueError("应付账款与合并表不平")
        if material and not j:
            known = sum(number(r["raw"][0]) for r in material)
            if known > parts["账龄"]:
                raise ValueError("已证材料超过总额")
            parts["经营"] += known
            parts["账龄"] -= known
        lo = parts["长期"]
        hi = lo + parts["未明"] + parts["账龄"]
        split[end] = dict(
            operating=float(parts["经营"]),
            project_min=float(lo),
            unknown=float(hi - lo),
            project_max=float(hi),
            total=float(amount),
        )
    return split


def calculate(x, flow, perpetuity):
    # 复用原 CPU 租约/逐股收割协议；这一步不调用估值函数。
    pages = x["pages"]
    rows = payable(pages, x["ap_page"])
    details = {}
    for table, named in x["locators"].items():
        for key, loc in named.items():
            p, i = loc
            line = pages[str(p)].splitlines()[i - 1]
            details[key] = dict(
                table=table, page=p, line=i, evidence=line, raw=MONEY.findall(line)
            )
    material = [
        v
        for v in details.values()
        if v["table"] == "逾期材料" and "待付材料款" in v["evidence"]
    ]
    return dict(
        code=x["code"],
        ap_rows=rows,
        breakdown=ap_split(rows, x["total"], material),
        lines=details,
        unit="元",
        ap_columns=["期末", "期初"],
        scope="合并附注",
    )
