"""V2.10 以独立期末组合接入原经营、相对、反解和压力切片。"""

import re
from pathlib import Path

from .data import atomic_json
from .research_work import read
from .review_time import instant
from .value_daily import ROOT
from .value_joint_evidence import windows
from .value_outlook_inputs import build_item, shares
from .value_panel_inputs import comparison, revisions
from .value_range_debt import quoted, focus
from .value_range_evidence import VERSION, extract, review
from .value_recheck import nine_months
from .value_recheck_tables import MONEY, number
from .value_note_source import now

BUSINESS = {
    "000677.SZ": (
        "帘帆布",
        "p13占九成，按披露组合不变测试。四川佑盾9月底出表，9M收入含处置前经营，需剔除同期并表差。p4–5投资收益不入EBIT，处置收款已在现金。p51–52博莱特受控，12/22执行和解属合并内，不重复扣母公司欠款；外部少数权益分派未定。",
    ),
    "603015.SH": (
        "工业控制类",
        "p129三类产品成本分列，未取到该分部同期增速，固定占比。p125、157长期应付款为关联拆借；9月须单证。12/8公告首款4亿新台币已收，交割未完，在交割前按等额履约义务抵销，不当收益。另查基金实缴、后续交割与税。",
    ),
    "000680.SZ": (
        "工程机械主机产品",
        "主机收入增速不能保证回款。按账龄未拆部分分配，核9月底工程采购、回购结算及长期应付款。",
    ),
    "000729.SZ": ("啤酒行业", "新租拆分与淡季回款影响大；p7:5–8载10/19派息，扣一次。"),
    "688041.SH": (
        "高端处理器",
        "按现金附表折摊，固定及使用权折旧与附注差异保留。分部固定占比；研发资本化、折摊重分类或摊薄使条件失效。",
    ),
    "002139.SZ": (
        "新能源",
        "p23新能源毛利与规模路径；若其他实为资本采购或回购再行结算则重分。",
    ),
}
EVENTS = {
    "000677.SZ": ("1225736631", [(3, i) for i in (4, 19, 22, 25, 34)]),
    "603015.SH": ("1225710660", [(1, 20), (2, 3), (2, 5)]),
    "000729.SZ": ("000729.SZ", [(7, i) for i in (5, 6, 7, 8)]),
}
GAPS = {
    "300487.SZ": "补转股时点、本息与剩余摊薄，不能用股差冲减转债",
    "300298.SZ": "三诺转债到期结果公告1225736784；须分离9月到期内账面本息、12月实付和转股，不能全额再扣",
    "300620.SZ": "p2安捷讯99.97%过户和新转债登记，配套资金尚在推进，需购买日并表、现金与稀释桥",
}


def stock_change(capital, direct, retired=0):
    return capital - retired == direct


def actions(root, model, c):
    if c in EVENTS:
        doc, loc = EVENTS[c]
        return quoted(read(root / "q3" / (doc + ".json")), loc)
    if c == "688041.SH":
        return quoted(
            read(model.parent / "q3/1225669706.json"),
            [(1, i) for i in (13, 14, 15, 17)],
        )
    if c in ("002139.SZ", "300620.SZ"):
        if c == "002139.SZ":
            slug, day, uid, ts = (
                "top",
                "2026-12-09",
                "disc/disk03/finalpage/2026-12-09/6e510bef-4340-4b84-8d10-9817946e2d44",
                "06:05:11.423252",
            )
            loc = [(1, i) for i in (15, 16, 17, 20)] + [(3, 1)]
        else:
            slug, day, uid, ts = (
                "optic",
                "2026-12-11",
                "download/disc/disk03/finalpage/2026-12-11/d0ff1a27-f129-467a-b656-3d7cadff458a",
                "06:05:39.551326",
            )
            loc = [(2, i) for i in (12, 16, 22, 27)]
        doc = dict(
            code=c,
            source=f"https://disc.static.szse.cn/{uid}.PDF",
            ann_date=day.replace("-", ""),
            first_seen_at=f"2026-12-27T{ts}+08:00",
            pdf=str(root / f"bank/{slug}.pdf"),
            text=str(root / f"bank/{slug}.txt"),
        )
        return quoted(doc, loc)
    return None


# 注册原文位置，不登记同比数值。跨页续表沿用其表头。
SEGMENT_HEADERS = {
    "000677.SZ": (13, 14, 16),
    "000680.SZ": (21, 11, 17),
    "000729.SZ": (17, 53, 55),
    "002139.SZ": (22, 48, 50),
    "603015.SH": (129, 7, 7),
    "688041.SH": (129, 9, 9),
}


def segment_header(c, doc):
    pg, lo, hi = SEGMENT_HEADERS[c]
    return quoted(doc, [(pg, i) for i in range(lo, hi + 1)])["lines"]


def segment_fields(line, header):
    """按版面横向重叠拼接竖向折行的列标题；百分号必须属于收入增幅列。"""
    cols = {}
    for row in header:
        for word in re.finditer(r"\S+", row["evidence"]):
            x = next(
                (
                    j
                    for j, (right, _) in cols.items()
                    if word.start() < right and word.end() > j
                ),
                word.start(),
            )
            cols[x] = (word.end(), cols.get(x, (0, ""))[1] + word.group())
    labels = [cols[x][1] for x in sorted(cols)]
    nums = list(MONEY.finditer(line["evidence"]))
    result = dict(sales=float(number(nums[0].group())))
    if "营业成本" in labels:
        result["cost"] = float(number(nums[1].group()))
        fields = labels[labels.index("营业收入") :]
        growth = r"营业收入(比上年同期|同比)增减"
    else:
        # 收入构成的本报告期、上年同期是跨两列的组标题。
        fields = [
            h for h in labels if h.startswith(("金额", "占营业收入比重", "同比增减"))
        ]
        growth = "同比增减"
    for idx, title in enumerate(fields):
        if re.match(growth, title) and idx < len(nums):
            cell = nums[idx]
            if "%" in title or line["evidence"][cell.end() :].lstrip().startswith("%"):
                result["yoy_pct"] = float(number(cell.group()))
    return result


def segment(c, p, action):
    line = p["proof"]["lines"]["segment"]
    label, reason = BUSINESS[c]
    header = segment_header(c, p["document"])
    info = dict(
        segment=label,
        page=line["page"],
        business=reason,
        **segment_fields(line, header),
    )
    if c == "000729.SZ":
        info["payments"] = [float(number(action["lines"][-1]["raw"][-1]))]
    return info


def index_limit(doc, cut):
    path = Path(doc["index"])
    idx = read(path)
    request, response = idx["request"], idx["response"]
    params = request["params"]
    count = len(response["announcements"])
    total = response["totalAnnouncement"]
    return dict(
        index=str(path),
        url=request["url"],
        query=params,
        received_at=request["received_at"],
        cut=cut,
        seen=count,
        total=total,
        remaining=total - count,
        has_more=response["hasMore"],
        text=f"巨潮公告索引 {params['seDate']}，取数 {request['received_at']}，补证截点 {cut}；"
        f"仅获 {count}/{total}，余 {total - count} 条未核，未穷尽；"
        f"后续查巨潮 {doc['code']} 同窗第 {params['pageNum'] + 1} 页（每页 {params['pageSize']} 条）并核对交易进展、付款及交割原件。",
    )


def group_corners(cases):
    groups = {}
    for i, h in enumerate(cases):
        # 期初只改变历史ΔWC；不重复估算相同的期末条件。
        groups.setdefault((h["end_project"], h["lease"]), []).append(i)
    return list(groups.values())


def build(dest, m, rows):
    model = Path(m["model"])
    root = dest.parent
    pub = read(model / "manifest.json")
    price = {r["ts_code"]: r for r in read(Path(pub["quotes"]))["rows"]}
    risk = read(Path(pub["risk"]))
    early = read(Path(pub["early"]))
    source = read(Path(pub["source"]) / "evidence.json")
    relative = read(Path(pub["relative"]))
    seller = read(Path(pub["seller_rows"]))
    cut = instant(m["cut"])
    caps = shares(
        read(ROOT / "financial" / pub["epoch"] / "catalog.json"), pub["day"], cut, rows
    )
    jobs = {}
    for c, r in rows.items():
        name = c + ".json"
        ck = dest / "checks" / name
        if ck.exists():
            jobs.update(read(ck)["jobs"])
            continue
        p = read(dest / "notes" / name)
        reports, omit = revisions(
            seller.get(c, []), pub["day"], instant(pub["seller_cut"])
        )
        row = dict(
            code=c,
            price=source[c]["current"],
            forecast=reports,
            omitted=omit,
            units="原万元/万元/元每股，选列元/元/元每股",
            seller_present=c in seller,
            shares=caps.get(c),
            jobs={},
            cut=m["cut"],
        )
        if c in BUSINESS or c in GAPS:
            doc = read(root / "q3" / name)
            q = nine_months(Path(doc["text"]).read_text())
            event = actions(root, model, c)
            retired = 0
            if c in ("002139.SZ", "688041.SH"):
                retired = int(
                    event["lines"][0]["evidence"]
                    .split("股")[0]
                    .strip()
                    .split()[-1]
                    .replace(",", "")
                )
            capital = q["cells"]["capital"]["value"]
            delta = caps[c]["shares"] - capital
            row.update(
                q3=dict(document=doc, **q), action=event, retired=retired, delta=delta
            )
            if (
                c in GAPS
                or not stock_change(capital, caps[c]["shares"], retired)
                or q["cells"]["basic_eps"]["value"]
                != q["cells"]["diluted_eps"]["value"]
            ):
                row["gap"] = GAPS.get(c, "股本与注销未闭合或稀释未解")
            else:
                sample = comparison(risk, source[c]["sw"], c, source)
                profile = segment(c, p, event)
                h = p["cases"][0]
                note_path = dest / "basis" / name
                if not note_path.exists():
                    atomic_json(
                        note_path,
                        dict(
                            p,
                            cells=dict(
                                p["cells"],
                                ap_project=dict(
                                    value=h["end_project"], unit="元", column="条件首格"
                                ),
                            ),
                            conditional=True,
                        ),
                    )
                note = dict(
                    code=c,
                    history=h,
                    period=p["period"],
                    industry=r["industry"],
                    evidence=str(note_path),
                    at=p["reviewed_at"],
                )
                item = build_item(
                    c,
                    source[c],
                    note,
                    relative[c],
                    root / "q3",
                    profile,
                    caps[c],
                    reports,
                    cut,
                    pub["macro"]["rates"],
                    prepared_quarter=q,
                )
                item.update(risk_sample=sample, action=event)
                item["facts"].update(
                    risk_sample={
                        k: b for k, b in sample.items() if k not in ("peers", "capital")
                    },
                    windows=windows(risk, early, c, sample),
                    model_version=VERSION,
                    peer_planned=False,
                    levered=[],
                    market_equity=price[c]["total_mv"] * 10000,
                )
                row["base"] = item
                ap9 = q["cells"]["acct_payable"]["value"]
                # 明确条件：九月与六月分类比例相同，不能把六月金额照搬，或让工程款超过总应付。
                ap6 = p["proof"]["breakdown"]["期末"]["total"]
                variants = {"五项列示": 0}
                if c == "603015.SH":
                    row["index_limit"] = index_limit(event["document"], m["cut"])
                    row["loan"] = dict(
                        h1=quoted(
                            p["document"], [(125, 8), (157, 28), (157, 29), (157, 30)]
                        ),
                        q3=quoted(doc, [(6, 43)]),
                    )
                    variants["长期应付款仍为拆借"] = float(
                        number(row["loan"]["q3"]["lines"][0]["raw"][0])
                    )
                for i, indices in enumerate(group_corners(p["cases"])):
                    h = p["cases"][indices[0]]
                    project = ap9 * h["end_project"] / ap6
                    for j, (title, bump) in enumerate(variants.items()):
                        key = f"{c}-{i}-{j}"
                        row["jobs"][key] = dict(
                            issuer=c,
                            source_indices=indices,
                            scenario=title,
                            project9=project,
                            extra_debt=bump,
                            ap9=ap9,
                            ap6=ap6,
                        )
                        put(
                            dest,
                            key,
                            dict(
                                item["facts"],
                                history=h,
                                project_h1=project,
                                debt=item["facts"]["debt"] + bump,
                            ),
                        )
        jobs.update(row["jobs"])
        atomic_json(ck, row)
    return jobs


def put(dest, key, x):
    path = dest / "models/inputs" / (key + ".json")
    if not path.exists():
        atomic_json(path, dict(facts=dict(code=key, model_version=VERSION, issuer=x)))


def prepare(dest, intake):
    origin = read(intake)
    model = Path(origin["model"])
    parent = Path(origin["parent"])
    pub = read(parent / "published.json")
    if pub["version"] != "mt1.v2.9.1" or pub["day"] != "2026-12-25":
        raise ValueError("需12/25 R2母版")
    rows = {r["code"]: r for r in origin["h1_by_code"]}
    for c in origin["priority_q3"]:
        path = dest / "focus" / (c + ".json")
        if not path.exists():
            atomic_json(path, focus(dest.parent, model, c))
    extract(dest / "extract", rows.values(), model)
    for r in rows.values():
        review(dest, r)
    clock = dest / "cut.json"
    if not clock.exists():
        atomic_json(clock, dict(at=now()))
    m = dict(
        version=VERSION,
        intake=str(intake),
        model=str(model),
        parent=str(parent),
        cut=read(clock)["at"],
        parent_at=pub["published_at"],
        frozen_at=pub["frozen_at"],
        codes=list(rows),
        priority=list(origin["priority_q3"]),
    )
    jobs = build(dest, m, rows)
    for c in m["priority"]:
        record = read(dest / "focus" / (c + ".json"))
        if record["book"]:
            x = read(Path(record["inputs"]))["facts"]
            # 全额分类旧宽格已经包含CP；只补两个不同的债务组合。
            for j, debt in enumerate(
                [record["bounds"]["gross"][0], x["debt"] + record["book"]["cp"]]
            ):
                key = f"{c}-cp-{j}"
                put(dest, key, dict(x, debt=debt, model_version=VERSION))
                jobs[key] = dict(issuer=c, scenario=["续存最小列", "列示另含短融"][j])
    return dict(m, jobs=jobs, registered_at=now())
