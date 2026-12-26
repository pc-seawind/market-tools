"""沿用同币种、同截止日、同窗风控数据；保留每组落选分母。"""

from pathlib import Path

from . import value_joint_model, value_panel_model, value_range_cost
from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_joint_evidence import DEBT, leverage
from .value_outlook import compute
from .value_outlook_inputs import amounts, quarter
from .value_range_evidence import VERSION

SCOPE = {
    "601579.SH": "古越、金枫为黄酒；亏损金枫无适用税盾。宽组加张裕葡萄酒与百润预调酒/香精，均为成熟品牌消费敏感性，非黄酒行业值。张裕按A股行情等权代理B股。",
    "300832.SZ": "试剂核心为美康、科美、亚辉龙、安图，成熟盈利诊断业务；宽组含其他检验技术路线、试剂耗材，不能等同化学发光。",
    "600210.SH": "饮料包装近邻金富；扩围至盈利软包装永新和沪江材料，客户、材质和资本强度不同，非纯饮料。",
    "600699.SH": "从威迈斯同窗迁移量产汽车零部件，另纳车载电源威迈斯。仅宽组：安全系统、电子、热管理和内饰不同，A/H按A股等权。",
    "002304.SZ": "成熟白酒；沿用老窖、汾酒、舍得、水井坊盈利组，另保留无效样本；价格带与去库存不同，多窗不新增公司。",
}


def prepare_peers(dest, m, prior):
    pub = read(Path(m["parent"]) / "published.json")
    peers = read(prior / "study/peer.json")
    delta = read(prior / "extra/delta.json")
    manual = read(prior / "annotated/manifest.json")["addition"]
    quotes = {r["ts_code"]: r for r in read(Path(pub["quotes"]))["rows"]}
    folder = dest / "peers"
    for c, scope in SCOPE.items():
        path = folder / "inputs" / (c + ".json")
        if path.exists():
            continue
        item = pub["items"][c]
        x = read(Path(item["inputs"]))["facts"]
        old = read(Path(item["result"]))
        base = x.pop("saved") if "saved" in x else old["extension"]

        def source(code, doc, sheet):
            cells = sheet["cells"]
            vals = amounts(cells)
            out = dict(
                code=code,
                document=doc,
                cells={
                    k: cells[k]
                    for k in (*DEBT, "income_tax", "total_profit", "fin_exp_int_exp")
                    if k in cells
                },
            )
            if sheet["conflicts"] or not set(DEBT) <= vals.keys():
                return dict(out, reason="五项未齐或冲突")
            return dict(
                out,
                **leverage(
                    vals,
                    quotes[code]["total_mv"] * 10000,
                    x["windows"]["120"]["peers"][code],
                ),
            )

        if c == "601579.SH":
            group = []
            for k in ("600059.SH", "600616.SH", "000869.SZ", "002568.SZ"):
                doc = read(dest.parent / "q3" / (k + ".json"))
                group.append(source(k, doc, quarter(Path(doc["text"]).read_text())))
            stages = {"新报·黄酒": group[:2], "新报·酒类宽组": group}
        elif c == "600699.SH":
            k = "688612.SH"
            q = read(Path(pub["items"][k]["inputs"]))["q3"]
            stages = {
                "同窗迁移": peers[k],
                "迁移扩样": [*peers[k], source(k, q["document"], q)],
            }
        else:
            stages = {"原样": peers[c]}
            if c in delta:
                pool = peers[c] + delta[c]
                add = manual[c]
                merged = [
                    dict(add, document=read(Path(add["source"])))
                    if r["code"] == add["code"]
                    else r
                    for r in pool
                ]
                codes = (
                    {"300439.SZ", "688468.SH", "688575.SH", "603658.SH"}
                    if c == "300832.SZ"
                    else {"003018.SZ"}
                )
                stages.update(
                    {
                        "扩样": pool,
                        "补页": merged,
                        "近业": [r for r in merged if r["code"] in codes],
                    }
                )
        for group in stages.values():
            for r in group:
                if "asset" not in r or "observed" in r:
                    continue
                doc = r["document"]
                if (
                    instant(doc["first_seen_at"]) > instant(m["cut"])
                    or doc["ann_date"] > "20261225"
                ):
                    raise ValueError("同行迟见")
                r["quote"] = quotes[r["code"]]
                # 仅补原同行表未留的合并利息，不将空项作零；取数失败保留缺格。
                if "fin_exp_int_exp" in r["cells"]:
                    interest = r["cells"]["fin_exp_int_exp"]
                else:
                    try:
                        interest = quarter(Path(doc["text"]).read_text())["cells"].get(
                            "fin_exp_int_exp"
                        )
                    except (ValueError, StopIteration) as exc:
                        r["interest_gap"] = str(exc)
                        interest = None
                value = interest and interest["value"]
                r.update(
                    interest=interest,
                    observed=value * 4 / 3 / r["debt"]
                    if value is not None and value >= 0 and r["debt"]
                    else None,
                )
        atomic_json(
            path,
            dict(
                facts=dict(
                    code=c,
                    model_version=VERSION,
                    x=x,
                    a=base["assumptions"],
                    old=dict(
                        dcf=base["cases"]["基"]["dcf"],
                        adjusted=old["cost"]["adjusted"],
                        source=item["result"],
                    ),
                    scope=scope,
                    groups=stages,
                )
            ),
        )
    compute(
        folder,
        list(SCOPE),
        extension=value_panel_model,
        layers=(value_joint_model, value_range_cost),
    )
