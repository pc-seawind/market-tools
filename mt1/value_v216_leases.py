"""补读合并现金流及租赁，不把应付/费用列当作已付。"""

from decimal import Decimal as D
import re


def residual(row):
    keys = ("lease_payments", "lease_unrecognized", "current_lease", "lease_liab")
    if any(row.get(k) is None for k in keys):
        return None
    gross, interest, current, long = (D(str(row[k])) for k in keys)
    return str(gross - abs(interest) - current - long)


def calculate(job, flow, perpetuity):
    result = {}
    for tag, p in job["docs"].items():
        lines = {}
        for page, body in enumerate(
            p["text"].split("\f") if p["text"] is not None else (), 1
        ):
            for i, line in enumerate(body.splitlines(), 1):
                raw = "".join(line.split())
                if re.search(
                    r"分配股利.*偿付利息|偿还债务支付|支付其他与筹资|支付的租赁|与租赁相关的总现金流出|租赁负债本金|支付.*租赁负债|支付.*租金|付现利息|购建.*长期资产支付|支付的.*工程款|支付的.*设备款|支付.*借款利息|支付.*融资租赁|偿还.*租赁|银行存款.*受限",
                    raw,
                ):
                    lines[f"{page}:{i}"] = line
        cells = p["cells"]
        rows = {}
        for prefix in ("opening.", ""):
            if prefix and tag == "Q":
                continue
            x = {
                k[len(prefix) :]: v["value"]
                for k, v in cells.items()
                if k.startswith(prefix)
                and not k[len(prefix) :].startswith("opening.")
                and "value" in v
            }
            x["lease_residual"] = residual(x)
            if x.get("lease_liab") is not None and x.get("current_lease") is not None:
                x["lease_discounted"] = str(
                    D(str(x["lease_liab"])) + D(str(x["current_lease"]))
                )
            if (
                x.get("c_cash_equ_end_period") is not None
                and x.get("excluded_total") is not None
                and x.get("money_cap") is not None
            ):
                x["cash_unallocated"] = str(
                    D(str(x["money_cap"]))
                    - D(str(x["c_cash_equ_end_period"]))
                    - D(str(x["excluded_total"]))
                )
            rows[
                "20251231" if prefix else ("20260630" if tag == "H" else "20260930")
            ] = x
        result[tag] = dict(
            doc=p["doc"], lines=lines if p["text"] is not None else None, rows=rows
        )
    return dict(code=job["code"], links=result)
