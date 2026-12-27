"""按版本增量汇编。原表、旧缺项和改判依据可分别追溯。"""

import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now
from .value_range_report import csv_rows
from .value_v213 import table
from .value_v214_projection import archived
from .value_v214_annex import compressed
from .value_v215_r2_credit import VERSION
from .value_v215_r2_register import ACTION

EVENTS = Path(__file__).parents[1] / "docs/value-v215-r2/events.psv"
# 元与股的差只用作追查线索；从登记、实施、期权月报或股本双列恢复两端。
GAPS = {
    "002028.SZ": "行权仅证末段+169700；先段404799未分解，不用差倒算所得",
    "688766.SH": "资产对价股+1189381已登记，不把非现金发股作募资",
    "000829.SZ": "现金发行+218693982验资，净额不等于余现，两期置换未核实际划转",
    "002981.SZ": "注销-96000已办，实付本金1444128，利息另核",
    "300009.SZ": "注销-62500已完成，实施分派复核分母，支付日另核",
    "600097.SH": "1225526698 p90:4-16 七53期初末分列410000000元/240936559股；p21:9合并、p23:34母公司、p35:21-31历史置换。不作169063441股注销",
    "603097.SH": "10/20注销-320600完成；华辰转债调价不加股",
    "603228.SH": "-164518+19339+25977至11月底1075230227；12月余差115400未分解，另回购不当注销",
    "605169.SH": "已登记新发10279970，库存720030另列；另5056000库存过户不增股，71500000元9月已收",
    "688525.SH": "注销安排-1220021与期末吻合，不代登记回执；新一轮619839不冲股本",
}
AP = {
    "688206.SH": "H1 p174/203固定折旧7689839.74/7217569.71，p179/203使用权5827609.93/5574380.14；核并表口径、税盾及1225648802专户置换实际日",
    "000529.SZ": "子公司收齐尾款非归母自由现金；基金认缴非付款。合并调整经营亏损，核冻品价差及冷库租赁",
    "002981.SZ": "1225450976 p95累计折旧期初末193236.65，计提栏空；p112:27本期空、上期19323.66。期初末净386473.28不能证明零折旧；核租赁台账、税盾和注销利息",
    "300851.SZ": "股东会通过不等于并表；稳态利润非正，须查交割、验收及摊薄。首笔不重扣，869600股不作注销",
    "600916.SH": "9M交易性金融负债3310827592.40元未拆还金本金；核租赁数量/金价、套保与存货跌价配对，非工业借款整体入桥",
    "688613.SH": "1225650661延期、1225650845监管函；无三表两期，先取更正及季报全文，再对H1固定折旧差",
}
CAP = {
    "000680.SZ": "工程机械主机；回购结算及长期应付款仍须核9月底合同，不能从账龄剥离",
    "002415.SZ": "可交换债在股东层；集团对子公司担保1225655731待代偿回单",
    "000729.SZ": "三季报p7:5-8载10/19派息，旧扣281853934.10元一次，另核结算及定存解限",
    "001339.SZ": "注销-951730、7643124元在9月内；10623600份期权非实际增发，过审待注册",
    "600309.SH": "回购预案与专项贷款承诺不作为已付或已提款，须查成交和借款凭证",
    "688041.SH": "11/13注销库存520125股；不重扣现金；上市不足5年",
    "000677.SZ": "执行终结附恢复条件，不冲销全部债务；须核和解履行和利息",
    "000810.SZ": "12/16注销90000股实付622800元沿用，未另扣负少数",
    "002139.SZ": "9M面值与直接股数差6266600；原档仅季报，查回购注销及行权明细，不倒推现金",
    "002531.SZ": "注册批复期限12个月，非交割；查实际发行结果及专户",
    "002999.SZ": "解限非发行，尚缺分派及新增担保付款核销凭据",
    "603015.SH": "台湾主体首期收款不等于全部出售回笼；查交割、税及上划",
    "688183.SH": "9/17登记22669833股，发行净额2519680466.29元已在9月，沿用11月底回购129999518.49元一次",
    "000028.SZ": "保留医药分销长应付口径；查票据追索、融资及受限存款回单",
    "002241.SZ": "直接股数比9M面值多1458498，待登记明细；可行权及期权注销不代实发",
    "600276.SH": "10–11月回购实付83420400元旧桥已扣，库存过户待收款，不重复累计",
    "000568.SZ": "沿用1225639079 p6:4-8、p3:36-39；查渠道回款及分红付款",
    "000737.SZ": "1225513792 p9:14载2021重组，12/10归还专户非新增余现；沿用占款重叠单列",
    "000852.SZ": "注销款在9月内；另核闲置募集资金理财余额与长期应付",
    "600132.SH": "分派仅按实施额全付条件，查代付以及少数股东分流",
    "600630.SH": "1998置换在窗前；1225524211 p114:13收少数股权支付1540000元已在H1；短档非正不改",
    "688818.SH": "1225519340 p145:22-27为2月IPO新发173700000股；上市前无样本；分派仍按原实施条件",
}


def replace_legs(row, legs):
    for k, value in legs.items():
        if k.endswith("_open"):
            if value:
                row.pop(k[:-5], None)
        else:
            row.pop(k + "_open", None)
        row[k] = value


def sample_summary(rows, axes):
    return dict(
        sample_rows=len(rows),
        samples=Counter(r["sample"] for r in rows),
        slot_count=len(axes),
        slots=Counter(r["status"] for r in axes),
    )


def audited(root):
    r = read(root / "audit/receipt.json")
    return dict(
        **r,
        reviewed=now(),
        currency="CNY",
        unit="元",
        period="20251231/FY2025",
        scope="合并",
        crosswalk=[
            [
                "PDF2,5",
                "年报55:13",
                "XYZH/2026CDAA4B0262，信永中和，2026/04/16无保留。目录称审计1–3，签字页实际印4；附注印页+5定位。",
            ],
            [
                "PDF49 印44 注10 年末余额、股利及累计利得",
                "年报100:31-62、124:66、66:18",
                "长沙银行1196216600.30、累计利得964675397.50、股利76459205.38与投资收益收现同额；韶山光大村镇银行9000000；长银五八358663000、利得69431800。合计1563879600.30。",
            ],
            [
                "PDF50 印45 注2、11",
                "年报100:64-69、102:6",
                "五八19000万股、16.9086%、估值1.8877元/股；物业成本法年末净134540651.80。",
            ],
            [
                "PDF53 印48 注16(1)(2)",
                "年报106:18",
                "其他权益工具应纳税差1034107197.50，递延税负258526799.39；另有可抵扣差5000000、递延税资1250000。非退出税单，不重扣。",
            ],
            [
                "PDF54 印49 注18",
                "年报19:41-45",
                "受限货币118658774.51，投资性房地产抵押账面76817416.36，不作额外余现。",
            ],
        ],
        decision="核对项目相符，补审计来源而非新退出；未证转让收款、税基、解押、费用或归母上划，不新增退出格。",
    )


def make(root, intake, parent):
    folder = root / "annex"
    old = read(parent / "forward/final/published.json")
    hist = archived(parent / "annex", "statements")
    registry = read(root / "notes/registry.json")
    refs = archived(parent / "annex", "refs")
    ap = archived(Path(read(intake / "intake.json")["prior_r2"]), "audit")
    cross = read(parent / "supplement/reconciliation.json")
    with EVENTS.open() as fp:
        events = {v["doc"]: v for v in csv.DictReader(fp, delimiter="|")}
    actions = []
    quarter = []
    capital = []
    allrows = []
    sources = {}
    caps = {r["code"]: r for r in table(parent / "annex/capital.csv")}
    quarters = {r["code"]: r for r in table(intake / "quarter-75.csv")}
    for c, r in registry.items():
        isq = c in quarters
        entry = quarters[c] if isq else caps[c]
        r["actions"] = []
        matches = read(root / f"notes/results/{c}.json")
        items = []
        if not isq and "doc" not in r["source"]:
            # 旧五家是独立归档：Q3网页/PDF是同一版本，索引页不是公告。
            extra = r["source"]
            for k, v in extra.items():
                if not v.get("announcement") or k == c[:6]:
                    continue
                date = v["announcement"].replace("-", "")
                if not "20261001" <= date <= "20261225":
                    continue
                record = dict(
                    code=c,
                    doc=k,
                    ann_date=date,
                    first_seen_at=v["saved_at"],
                    source=v["url"],
                    raw=v["raw"],
                    title="原件" + k,
                )
                if k.endswith("-Q3"):
                    r["versions"] = [record]
                else:
                    record.update(
                        reason=refs["keys"][c]["actions"]["note"], scope="独立原件"
                    )
                    r["actions"].append(record)
                    actions.append(
                        dict(
                            record,
                            body=True,
                            evidence="独立归档",
                            reviewed=matches["received_at"],
                        )
                    )
            r["index_count"] = len(r["versions"]) + len(r["actions"])
        for k, v in r["records"].items():
            if not (
                k in events
                or ACTION.search(v["title"])
                or v.get("topic") in ("回购注销", "发行重组")
            ):
                continue
            if k in events:
                v["verification"] = events[k]
                items.append(k + " " + events[k]["finding"])
            r["actions"].append(v)
            actions.append(
                {
                    f: v.get(f)
                    for f in (
                        "code",
                        "doc",
                        "title",
                        "ann_date",
                        "index_seen",
                        "first_seen_at",
                        "source",
                        "index",
                        "pdf",
                        "text",
                        "topic",
                        "asof",
                        "stage",
                        "paid",
                        "inventory",
                        "recognized",
                        "superseded_by",
                        "reason",
                        "pending",
                    )
                }
                | dict(
                    scope="20261001–20261225",
                    body=bool(v.get("text")),
                    reviewed=matches["received_at"],
                    evidence="逐项"
                    if k in events
                    else "正文定位"
                    if v.get("text")
                    else "仅索引",
                )
                | events.get(k, {})
            )
        actions_seen = [v for v in r["actions"] if v.get("text") or v.get("raw")]
        buydocs = [v["doc"] for v in r["actions"] if "回购" in v["title"]]
        pending = [
            v["doc"] for v in r["actions"] if not (v.get("text") or v.get("raw"))
        ]
        h = read(Path(r["paper"]))
        hdoc = h["document"]
        scan = matches["matches"][hdoc["doc"]]
        cols = h["cells"]
        evidence = {}
        pages = Path(hdoc["text"]).read_text().split("\f")
        for key, cell in cols.items():
            if cell.get("page") and cell.get("evidence"):
                loc = pages[cell["page"] - 1].splitlines()
                cell["h1_lines"] = [
                    i
                    for i, s in enumerate(loc, 1)
                    if s.strip() == cell["evidence"].strip()
                ]
            evidence[key] = cell
        row = dict(
            code=c,
            name=entry["name"],
            layer="仅财务补证" if isq else entry["layer"],
            h1=hdoc["doc"],
            h1_url=hdoc["source"],
            h1_date=hdoc["ann_date"],
            h1_seen=hdoc["first_seen_at"],
            paper=r["paper"],
            index_count=r["index_count"],
            actions=len(r["actions"]),
            bodies=len(actions_seen),
            buyback_ids=";".join(buydocs),
            pending_docs=";".join(pending),
            verified="；".join(items),
            checked=r["checked"],
            host=matches["host"],
            computed_at=matches["computed_at"],
            received_at=matches["received_at"],
        )
        row["next_source"] = (
            "查对应公告正文：" + ",".join(pending)
            if pending
            else "按代码查发行人股本变动、结算及年报附注；本地范围不是全公告"
        )
        for label, hits in scan.items():
            row[label] = ";".join(f"p{n}:{i}" for n, i, *_ in hits[:6])
        for k in (
            "capital",
            "shares",
            "st_borr",
            "lt_borr",
            "bond_payable",
            "non_cur_liab_due_1y",
            "lease_liab",
            "current_lease",
            "excluded_total",
            "acct_payable",
            "depr_fa_coga_dpba",
            "fa_accrued",
            "use_right_asset_dep",
            "rou_accrued",
            "rou_net",
            "amort_intang_assets",
            "lt_amort_deferred_exp",
            "basic_eps",
            "diluted_eps",
        ):
            cell = cols.get(k)
            if cell:
                row["H1_" + k] = (
                    str(cell["value"] if cell["value"] is not None else "空栏")
                    + "@p"
                    + str(cell.get("page"))
                    + ":"
                    + ",".join(map(str, cell.get("h1_lines", [])))
                )
        src = sources[c] = dict(
            h1=hdoc,
            cells=evidence,
            actions=r["actions"],
            quarter=r.get("source"),
            reviewed_at=matches["received_at"],
        )
        if isq:
            prev = old["recheck"]["items"][c]["review"]["evidence_v215"]
            q = prev.copy()
            if c == cross["code"]:
                hist["correction"] = dict(cross, previous=prev)
                doc = hist["docs"][c]
                doc["bridge_legs"] = cross["legs"].copy()
                doc["cells"].update(cross["proof"])
                replace_legs(q, cross["legs"])
            gate = read(Path(entry["prior_paper"]))["gates"]["shares"]
            src.update(shares=gate, ap=ap[c]["notes"])
            row.update(
                share_face_diff=q.get("share_face_diff"),
                basis=GAPS.get(
                    c, "无季报" if not q.get("doc") else "两端并列，不由金额反推行动"
                ),
                AP_closed=q["AP_closed"],
                AP_H1=q["AP_H1"],
                AP_FY=q["AP_FY"],
                remaining=AP[c] if c in AP else q["gap"] + "；" + q["next"],
                q3=q.get("doc"),
                face=q.get("cells_capital"),
                shares=q["prior_shares"],
                basic=q.get("cells_basic_eps"),
                diluted=q.get("cells_diluted_eps"),
            )
            if c in AP:
                q["gap"] = AP[c]
                q["next"] = "核上述未决，AP双期不再列为未查"
            q["unpriced"] = row["basis"] + "；" + row["remaining"]
            q.update(
                versions=len(r["versions"]),
                notices=len(r["notices"]),
                checked=row["checked"],
            )
            if c == "300851.SZ":
                row["buyback_count"] = len(buydocs)
                row["inventory"] = 869600
                row["asof_paid"] = "20261218"
            if c in ("300851.SZ", "002981.SZ"):
                paid = (
                    next(v["paid"] for v in r["actions"] if v.get("recognized"))
                    if c == "300851.SZ"
                    else 1444128
                )
                row.update(
                    cash_leg=str(-paid),
                    after_paid_only=str(Decimal(q["cash_after_claims"]) - paid),
                    payment_scope="仅对9/30桥扣一次实付本金或回购款，非期末余额，不叠加旧桥",
                )
            q.update(row)
            quarter.append(q)
            hist["registry"][c] = r
        else:
            info = refs["statements"][c]
            keys = {k: v for k, v in refs["keys"].items() if k.startswith(c)}
            source = r["source"]
            qid = source["doc"] if "doc" in source else source[c[:6] + "-Q3"]["id"]
            src.update(terms=keys, statement=info)
            row.update(
                alternate_review=keys[c]["actions"]["note"]
                if "doc" not in source
                else "",
                alternate_archive=";".join(source) if "doc" not in source else "",
                q3=qid,
                face=entry["q3_capital"],
                shares=entry["shares"],
                basic=entry["q3_basic_eps"],
                diluted=entry["q3_diluted_eps"],
                remaining=CAP[c],
                keys=";".join(keys),
                basis=entry["fail"],
                payments=entry["payments"],
            )
            capital.append(dict(entry, **row))
        allrows.append(row)
    hist.update(assembled=now(), version=VERSION)
    compressed(
        folder / "capital-registry.json.gz",
        {c: r for c, r in registry.items() if c in caps},
    )
    compressed(folder / "statements.json.gz", hist)
    compressed(folder / "evidence.json.gz", sources)
    for name, rows in [
        ("quarter-final", quarter),
        ("issuers", allrows),
        ("capital-22", capital),
        ("actions", actions),
    ]:
        csv_rows(folder / (name + ".csv"), rows)
    return allrows, quarter


if __name__ == "__main__":
    import sys

    root, intake, parent = map(Path, sys.argv[1:])
    with lock(root / "annex", blocking=False):
        make(root, intake, parent)
        atomic_json(root / "annex/audit.json", audited(root))
