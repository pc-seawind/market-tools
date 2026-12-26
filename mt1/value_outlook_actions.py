"""期后行动增量版：只读登记的公告索引、原件和上版逐股结果，不发网络取证请求。"""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

from .data import atomic_json
from .research_work import lock, read
from .review_time import instant
from .value_daily import ROOT
from .value_note_source import STATIC, now
from .value_outlook import compute
from .value_outlook_report import publish, write_csv

VERSION = "mt1.v2.6.1"

# 标题只用于分流，不能据“完成”“通过”等词推断现金流；未读正文的材料不自动记账。
TOPICS = (
    ("股东层", r"股份质押|质押登记|股东.*减持|权益比例|一致行动人.*可交换"),
    ("担保授信", r"担保|授信|贷款承诺"),
    ("回购注销", r"回购|注销"),
    ("激励持股", r"股权激励|限制性股票|股票期权|员工持股|解除限售"),
    ("发债兑付", r"融资券|债券|兑付"),
    ("资金运用", r"基金|理财|现金管理|股权转让|出售子公司|投资暨"),
    ("发行重组", r"发行股票|向特定对象|募集资金|重组|交易|北交信通|购买资产|发行股份"),
    (
        "其他材料",
        r"董事|股东会|声明|承诺|法律意见|章程|说明会|业绩|季度报告|活动记录|审计|提名|工商|证券变动",
    ),
)


def index(directory, names, day, cut):
    """同ID保留所有命中页；局部检索的首见可能早于合并索引。"""
    all_rows = {}
    groups = {}
    unfiltered = set()
    for name in names:
        page = read(directory / (name + ".json"))
        source = page["request"]
        seen = source["received_at"]
        if instant(seen) > cut:
            continue
        params = source["params"]
        if not params["searchkey"]:
            unfiltered.add(name)
            if params["seDate"].endswith(day):
                groups[params["stock"]] = page["response"]["totalAnnouncement"]
        for doc in page["response"]["announcements"]:
            key = doc["announcementId"]
            title = re.sub(r"<[^>]+>|\s+", "", doc["announcementTitle"])
            date = doc["adjunctUrl"].split("/")[1]
            item = all_rows.setdefault(
                key,
                dict(
                    doc=key,
                    stock=doc["secCode"],
                    day=date,
                    title=title,
                    source=STATIC + doc["adjunctUrl"],
                    pages={},
                    index_seen=seen,
                ),
            )
            item["pages"][name] = seen
            if instant(seen) < instant(item["index_seen"]):
                item["index_seen"] = seen
    coverage = []
    for stocks, n in groups.items():
        codes = {x.split(",")[0] for x in stocks.split(";")}
        docs = [i for i in all_rows.values() if i["stock"] in codes]
        primary = {i["doc"] for i in docs if unfiltered.intersection(i["pages"])}
        coverage.append(
            dict(
                stocks=sorted(codes),
                expected=n,
                primary=len(primary),
                unique=len(docs),
                recovered=[i["doc"] for i in docs if i["doc"] not in primary],
            )
        )
    return all_rows, coverage


def resolve(rows, reviewed, groups):
    """同公司同事项的累计实付取最后一份，非付款进展不覆盖已付款。"""
    names = {doc: name for name, *docs in groups for doc in docs}
    payments = defaultdict(list)
    for k, r in rows.items():
        r["event"] = names.get(k, r["title"])
        if k not in reviewed:
            continue
        fact = reviewed[k]
        r.update(fact)
        r["pending"] = fact.get("pending", "")
        if "paid" in fact:
            payments[r["stock"], r["event"]].append(r)
    for versions in payments.values():
        latest = max(versions, key=lambda r: (r["asof"], r["day"], r["doc"]))
        for v in versions:
            v["recognized"] = v is latest
            if v is not latest:
                v["superseded_by"] = latest["doc"]


def ledger(old, supplement, directory, config, day, cut):
    rows, coverage = index(directory, config["indexes"], day, cut)
    codes = {c[:6]: c for c in old}
    prior = {v["doc"]: v for item in old.values() for v in item["actions"]}
    if prior.keys() & config["reviewed"].keys():
        raise ValueError("增量原件已在上版处理，禁止重复记账")
    reports = {i["q3"]["document"]["doc"]: i["q3"]["document"] for i in old.values()}
    for k, r in rows.items():
        title = r["title"]
        topic = next(
            (t for t, pattern in TOPICS if re.search(pattern, title)), "未识别材料"
        )
        r.update(
            code=codes[r["stock"]],
            topic=topic,
            stage="仅索引",
            reason="不能从标题认定实付或发行",
            pending="待核原文与结算"
            if topic not in ("其他材料", "股东层")
            else "仅索引留档，未逐件核文",
        )
        if r["day"] >= day:
            r.update(
                stage="价格同日或以后",
                pending="未证实收盘前可见",
                reason="仅留档，不前置至价格日",
            )
        elif k in reports:
            r.update(
                stage="三季报",
                reason="9月底起点，非期后新增",
                pending="",
                first_seen_at=reports[k]["first_seen_at"],
            )
        elif k in prior:
            r.update(
                stage="原桥已处理",
                reason=config["prior"][k],
                first_seen_at=prior[k]["first_seen_at"],
                pending=config["prior_pending"].get(k, ""),
            )
    docs = defaultdict(list)
    for k in config["reviewed"]:
        source = read(supplement / (k + ".json"))
        if instant(source["first_seen_at"]) > cut or source["ann_date"] >= day.replace(
            "-", ""
        ):
            raise ValueError(f"新增原文 {k} 晚于本版截点")
        rows[k]["first_seen_at"] = source["first_seen_at"]
        docs[rows[k]["code"]].append(source)
    resolve(rows, config["reviewed"], config["groups"])
    for r in rows.values():
        if r["stage"] != "仅索引":
            continue
        if r["topic"] == "回购注销" and any(
            x["code"] == r["code"]
            and x["event"] == r["event"]
            and x["day"] >= r["day"]
            and (x.get("recognized") or x["stage"] == "原桥已处理")
            for x in rows.values()
        ):
            r["reason"] = "同事项已有后续累计或结果，旧方案/进展不逐笔叠加"
    return rows, coverage, docs


def apply(item, rows, docs):
    facts = item["facts"]
    p = facts["profile"]
    facts["model_version"] = VERSION
    for doc in docs:
        r = rows[doc["doc"]]
        item["actions"].append(doc)
        p.setdefault("actions", []).append(doc["doc"])
        if r.get("recognized"):
            p.setdefault("payments", []).append(r["paid"])
            if r.get("asset_swap"):
                p["asset_swap"] = r["paid"]
            if "inventory" in r:
                p["treasury"] = r["inventory"]
        if "offer" in r:
            p["offer"] = r["offer"]


def write_ledger(dest, rows):
    headers = [
        "公司",
        "公告ID",
        "公告日",
        "事件",
        "分类",
        "阶段",
        "标题",
        "索引首见",
        "正文首见",
        "重合页",
        "披露累计或首笔元",
        "本版新增实付元",
        "被哪份覆盖",
        "处理依据",
        "未决",
        "原文",
    ]
    data = []
    for r in sorted(rows.values(), key=lambda v: (v["code"], v["day"], v["doc"])):
        data.append(
            [
                r["code"],
                r["doc"],
                r["day"],
                r["event"],
                r["topic"],
                r["stage"],
                r["title"],
                r["index_seen"],
                r.get("first_seen_at"),
                "/".join(r["pages"]),
                r.get("paid"),
                r["paid"] if r.get("recognized") else None,
                r.get("superseded_by"),
                r["reason"],
                r["pending"],
                r["source"],
            ]
        )
    write_csv(dest / "actions.csv", [headers, *data])
    write_csv(dest / "pending.csv", [headers, *(line for line in data if line[-2])])
    atomic_json(dest / "actions.json", rows)


def prepare(dest, parent, supplement, registry, key):
    cut = instant(key["evidence_at"])
    m = read(parent / "manifest.json")
    last = read(parent / "published.json")
    if not instant(last["published_at"]) < cut <= instant(now()):
        raise ValueError("须选在原版发布后、当前时钟内的新截点")
    cfg = read(registry)
    inputs = {c: read(parent / "inputs" / (c + ".json")) for c in m["codes"]}
    rows, coverage, docs = ledger(
        inputs, supplement, Path(m["work"]) / "q3", cfg, m["day"], cut
    )
    write_ledger(dest, rows)
    atomic_json(dest / "register.json", cfg)
    atomic_json(dest / "cohort.json", read(parent / "cohort.json"))
    req = [
        r
        for r in map(
            json.loads, (supplement / "requests.jsonl").read_text().splitlines()
        )
        if instant(r["at"]) <= cut
    ]
    atomic_json(dest / "requests.json", req)
    atomic_json(dest / "prior-requests.json", read(parent / "requests.json"))
    counts = {}
    for c, item in inputs.items():
        sub = [r for r in rows.values() if r["code"] == c]
        counts[c] = dict(
            total=len(sub),
            pending=sum(bool(r["pending"]) for r in sub),
            unknown=sum(r["topic"] == "未识别材料" for r in sub),
            updated=c in docs,
        )
        item["action_review"] = dict(counts[c], records=sub)
        if c in docs:
            apply(item, rows, docs[c])
        else:
            atomic_json(
                dest / "results" / (c + ".json"),
                read(parent / "results" / (c + ".json")),
            )
        atomic_json(dest / "inputs" / (c + ".json"), item)
    m.pop("reused_results", None)
    m.update(
        key,
        version=VERSION,
        registered_at=now(),
        edition="期后行动增量修订",
        parent_at=last["published_at"],
        prior_requests=m["requests"],
        prior_failures=m["failures"],
        requests=len(req),
        failures=[r for r in req if "error" in r],
        index_coverage=coverage,
        action_counts=counts,
        updated=list(docs),
        reused_codes=[c for c in m["codes"] if c not in docs],
    )
    atomic_json(dest / "manifest.json", m)
    return m


def revise(dest, parent, supplement, registry, at):
    parent, supplement, registry = (
        parent.resolve(),
        supplement.resolve(),
        registry.resolve(),
    )
    if dest.resolve().is_relative_to(ROOT) or dest.resolve().is_relative_to(parent):
        raise ValueError("增量版不得写入原数据或上版目录")
    key = dict(
        parent=str(parent),
        supplement=str(supplement),
        registry=str(registry),
        evidence_at=at,
    )
    with lock(dest, blocking=False):
        receipt, manifest, request = (
            dest / f for f in ("published.json", "manifest.json", "request.json")
        )
        state = next((f for f in (receipt, manifest, request) if f.exists()), None)
        if state is None:
            atomic_json(request, key)
        else:
            m = read(state)
            if any(m[k] != v for k, v in key.items()):
                raise ValueError("禁止跨截点或不同来源复用同一目录")
            if state == receipt:
                m.pop("items")
                return dict(m, reused=True)
        if state != manifest:
            m = prepare(dest, parent, supplement, registry, key)
        compute(dest, m["updated"])
        return publish(dest, m)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    for arg in ("parent", "registry", "supplement"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--at", required=True)
    print(json.dumps(revise(**vars(parser.parse_args())), ensure_ascii=False))
