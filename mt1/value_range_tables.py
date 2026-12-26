"""V2.10 只读 CPU 切片。合并应付附注与两期总账；不从账龄推断性质。"""

import re

if __package__:
    from .value_recheck_tables import MONEY, number, ap_split

OPERATING = {
    "购货款",
    "货款",
    "应付货款",
    "费用类",
    "费用",
    "费用款",
    "材料款",
    "应付材料款",
    "应付商品款",
    "运维费",
    "应付运费",
    "应付加工费",
    "应付运输费",
    "应付外协加工费",
    "应付货款及委外加工费",
    "购买商品及接受劳务",
    "材料采购款",
    "运费",
    "应付采购货款",
    "待结算货款",
    "应付存货采购",
    "材料采购",
    "应付展会款",
}
INVESTMENT = {
    "长期资产购置款",
    "应付长期资产采购款",
    "长期资产款",
    "应付长期资产款",
    "长期资产采购",
}


def nature(label, own):
    if label in OPERATING:
        return "经营"
    if label in INVESTMENT or (
        own and label in {"工程款", "设备款", "购买设备及工程款"}
    ):
        return "长期"
    if re.search(r"[一年二三四五六七八九十\d]+年", label):
        return "账龄"
    return "未明"


def record(pg, n, line):
    return dict(page=pg, line=n, evidence=line, raw=MONEY.findall(line))


def parse_rows(pages, start, own=False):
    rows = []
    header = columns = unit = False
    for pg in (start, start + 1):
        for n, s in enumerate(pages[str(pg)].splitlines(), 1):
            label = "".join(s.split())
            if not header:
                header = (
                    pg == start
                    and label.endswith("应付账款列示")
                    and "其他应付款" not in label
                )
                continue
            if re.search("其他应付款|预收款项|账龄超过|逾期的重要", label):
                raise ValueError("应付表未闭合")
            if re.search(r"单位[:：]元", label):
                unit = True
            if re.search("期末余额.*期初余额", label):
                columns = True
                continue
            if (
                not label
                or "半年度报告" in label
                or label.isdecimal()
                or re.fullmatch(r"\d+/\d+", label)
            ):
                continue
            row = record(pg, n, s)
            raw = row["raw"]
            if not raw:
                if columns and label not in {"项目", "期初余额", "期末余额"}:
                    raise ValueError(f"p{pg}:{n} 空栏或换行未拆：{label}")
                continue
            if not columns or not unit or len(raw) != 2 or not label.endswith(raw[1]):
                raise ValueError(f"p{pg}:{n} 两列/单位未定位：{label}")
            name = label.split(raw[0])[0]
            if not name or any(number(v) < 0 for v in raw):
                raise ValueError(f"p{pg}:{n} 缺表头或负值：{label}")
            end = name == "合计"
            rows.append(dict(row, row=name, kind="合计" if end else nature(name, own)))
            if end:
                return rows
    raise ValueError("缺合并应付明细/合计")


def calculate(x, flow, perpetuity):
    result = dict(
        code=x["code"], unit="元", scope="合并附注", ap_columns=["期末", "期初"]
    )
    pages = x["pages"]
    result["lines"] = {
        k: record(p, n, pages[str(p)].splitlines()[n - 1])
        for k, (p, n) in x["loc"].items()
    }
    # 原七家已有独立、审定的分拆，任务只提取新证据。
    if x["prior"]:
        return dict(result, prior=x["prior"])
    if len(x["header"]) != 1:
        return dict(result, gap="未定位唯一合并应付账款列示")
    try:
        rows = parse_rows(pages, x["header"][0], x["own"])
        result["ap_rows"] = rows
        result["breakdown"] = ap_split(rows, x["total"], [])
    except ValueError as err:
        result["gap"] = str(err)
    return result
