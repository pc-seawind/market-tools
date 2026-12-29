"""新列补证：沿用 V4.3 同一批公司及原报告；协调端限速、不取旧预测、不接自动任务。"""

import sys
from pathlib import Path
from .growth_v34 import DOC
from .growth_v34_bridge import table
from .research_work import read, lock
from .value_evidence import fetch
from .value_note_source import now
from .data import atomic_json

V = "mt1.growth.4.11"
F = "ts_code,end_date,report_type,ann_date,f_ann_date,"
BASE = DOC / "growth-v43"


def extra(held):
    # 原财报中未登记的经营资产/融资分类列。旧收入、成本与现金流不重取。
    b = (
        "fix_assets,fix_assets_total,cip,cip_total,intan_assets,use_right_assets,"
        "contract_assets,receiv_financing,notes_payable,goodwill,total_assets,"
        "money_cap,total_hldr_eqy_inc_min_int"
    )
    if held:
        yield "balancesheet", b + ",prepayment"
    else:
        yield (
            "balancesheet",
            b + ",accounts_receiv,notes_receiv,acct_payable,adv_receipts",
        )
        yield (
            "income",
            "biz_tax_surchg,sell_exp,admin_exp,rd_exp,operate_profit,total_profit,income_tax",
        )


def collect(root):
    path = root / "history"
    with lock(path, blocking=False):
        if (path / "done.json").exists():
            print(read(path / "done.json"))
            return
        spec = path / "plan.json"
        if not spec.exists():
            members = table(BASE / "run/sources.csv")
            atomic_json(
                spec,
                dict(
                    version=V,
                    start=now(),
                    firms=members,
                    query="合并报表，营业成本、收入、存货、预收等原值复用，新项目按可用列披露，非零填。",
                    clock="沿用原 12/28 财务截点、12/29 对照价；按最早披露可得日，不把采集日期倒推。",
                    outside="原33家同行，不包含六个持股；存储、光学、板、服务器供应链按原组；两个港股不借A股样本。",
                    test="年末→次次年：原报告二年预测相对倍率、原斜率延续、第二年不增长、当时同行增长。报告保留当时同一机构同一表，缺年不替换。对齐收入、增长、毛利额和核心利润；按年度及逐公司留一。",
                    later="用已见前期同比、利润率偏离及实物资本/营运资本估测后续可留存增长、固定资产和周转强度；每步先拟合经营，再求现金与边际回报；并列自身不变、回归及公司考核，不按价格择优。公司年先滚动检验，全部回放非事前。",
                    bounds="沿用 value_evidence.fetch 0.8s 冷却、25s 单次、不重试、受控新增字段39+33个投影；无行情、付费、新账户。",
                ),
            )
        ledger = []
        for m in read(spec)["firms"]:
            for api, fields in extra(m["held"] == "True"):
                c = m["ticker"]
                file = path / f"{c}-{api}.json"
                doc = fetch(
                    file,
                    api,
                    ts_code=c,
                    start_date="20140101",
                    end_date="20261228",
                    report_type="1",
                    fields=F + fields,
                )
                if doc["has_more"] or not doc["rows"]:
                    raise ValueError((c, api, "原始应答未完整"))
                ledger.append(
                    dict(
                        ticker=c,
                        api=api,
                        fields=doc["fields"],
                        n=len(doc["rows"]),
                        seen=doc["fetched_at"],
                    )
                )
                print(c, api, len(doc["rows"]), doc["fetched_at"], flush=True)
        atomic_json(path / "done.json", dict(version=V, finished=now(), sources=ledger))


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
