"""首版隔离发布之后的补证。保留母版未决原行，不改模型、原观察或发布时钟。"""

import json
from pathlib import Path
import sys

from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_outlook_report import write_csv

FOLLOW = {
    "1225740642": "p1网宿12/22已注销18820500股，2495684777→2476864277；与价格日一致，不再扣。",
    "1225701252": "p2网宿11月底累计12215100股、182903125.45元；9月桥按万元披露，差25.45元另测，不叠加。",
    "1225692973": "p1–2均胜首次604200股、10558274元，含于12/2累计1575300股、30019233元。",
    "1225702536": "p4联德7000股×9.57元另有同期存息，方案非注销回执，分支只测本金；与17万股市场回购分开。",
    "1225663558": "p1华瓷11/12解禁38373425股；5月增发已入291958338股，不作11月新增。",
    "1225655029": "p2威迈斯10月底累计4401521股、13506.79万元，包含10/24前累计；不与12/1累计相加。",
    "1225619072": "p2威迈斯累计4191965股、13005.97万元，非本月单次额。",
    "1225733769": "p1英特股东国贸集团可交换债的质押登记，不是上市公司增债、增发或短融清算。",
    "1225599501": "p1水羊持股计划开户非付款；10/14披露过户另列，购股价到账日仍缺。",
    "1225462065": "p1新产业8/5授予4138000股、35元/股，来源为回购股。归属及除息后实际价待核。",
}


def scenarios(items):
    # 附录只对已发布基档的权益和股数做条件换算。
    def alt(code, delta, count):
        case = items[code]["cases"]["基"]
        shares = case["bridge"]["shares"] + count
        equity = case["dcf"]["equity"] + delta
        return dict(
            code=code,
            delta_equity=delta,
            delta_shares=count,
            shares=shares,
            value=equity / shares,
        )

    return {
        "网宿累计精度条件": alt("300017.SZ", 25.45, 0),
        "联德注销本金不含未定利息": alt("605060.SH", -66990, -7000),
        "新产业扣库存股后按授予价全归属": alt(
            "300832.SZ", 4138000 * 35, 4138000 - 4147588
        ),
    }


def appendix(work):
    base = work / "study"
    dest = work / "appendix"
    with lock(dest, blocking=False):
        receipt = dest / "receipt.json"
        if receipt.exists():
            return read(receipt)
        pub = read(base / "published.json")
        original = read(Path(pub["parent"]) / "actions.json")
        docs = read(base / "review.json")
        later = {
            k: dict(read(work / "after" / (k + ".json")), review=v)
            for k, v in FOLLOW.items()
        }
        entries = dict(original)
        cells = [
            [
                "代码",
                "公告ID",
                "公告日",
                "全文当地首见",
                "字段",
                "页",
                "列",
                "行",
                "单位",
                "原值",
                "数值",
                "排除依据",
                "原件",
            ]
        ]
        full = {}
        for c in pub["codes"]:
            i = read(base / "inputs" / (c + ".json"))
            entries.update(i.get("announcement_index", {}))
            full.update({a["doc"]: a for a in i["actions"]})
            full[i["q3"]["document"]["doc"]] = i["q3"]["document"]
            for source, fields in [
                (i["document"], i["h1_cells"]),
                (i["q3"]["document"], i["q3"]["cells"]),
            ]:
                for name, r in fields.items():
                    cells.append(
                        [
                            c,
                            source["doc"],
                            source["ann_date"],
                            source["first_seen_at"],
                            name,
                            *(
                                r.get(k)
                                for k in (
                                    "page",
                                    "column",
                                    "row",
                                    "unit",
                                    "raw",
                                    "value",
                                    "excluded",
                                )
                            ),
                            source["source"],
                        ]
                    )
        all_reviews = docs | later
        full.update(all_reviews)
        ledger = [
            [
                "公告ID",
                "代码",
                "标题",
                "公告日",
                "索引当地首见",
                "全文当地首见",
                "R2阶段",
                "R2原未决",
                "核文阶段",
                "补证",
                "原件",
            ]
        ]
        for k, r in (entries | all_reviews).items():
            prior = original.get(k, {})
            ledger.append(
                [
                    k,
                    r["code"],
                    r["title"],
                    r.get("ann_date") or r["day"],
                    r.get("index_seen"),
                    full.get(k, {}).get("first_seen_at"),
                    prior.get("stage"),
                    prior.get("pending"),
                    "发布后"
                    if k in later
                    else "研究截点"
                    if k in docs
                    else "已登记"
                    if k in full
                    else "索引",
                    r.get("review"),
                    r["source"],
                ]
            )
        write_csv(dest / "actions.csv", ledger)
        write_csv(dest / "cells.csv", cells)
        reviewed = [k for k, r in original.items() if r["pending"] and k in all_reviews]
        out = dict(
            study_at=pub["published_at"],
            registered_at=now(),
            original=len(original),
            pending=sum(bool(x["pending"]) for x in original.values()),
            reviewed_original=reviewed,
            first=len(docs),
            after=len(later),
            total=len(ledger) - 1,
            fields=len(cells) - 1,
            conditions=scenarios(pub["items"]),
            changes_study=False,
        )
        atomic_json(receipt, out)
        return out


if __name__ == "__main__":
    print(json.dumps(appendix(Path(sys.argv[1])), ensure_ascii=False))
