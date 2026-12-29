"""V4.8 以持股以外的原33个同行为事后验证集。公开目录，一处串行；不新增付费行情。"""

import sys
from pathlib import Path
from datetime import datetime
from urllib.parse import urlencode
from .growth_v34 import first
from .growth_v34_bridge import table
from .growth_v46_collect import latest46, client46
from .value_note_source import now
from .research_work import read, lock
from .data import atomic_json


def income48(root, ticker, group, held=False):
    extra = read(root.parent / "growth-v37/groups.json")
    sub = (
        "growth-v31/history"
        if held
        else "growth-v37/industry"
        if ticker in extra[group]
        else "growth-v34/industry"
    )
    return read(root.parent / sub / (ticker + "-income.json"))


def register48(root):
    firms = {}
    for a in table(root / "check/outsiders.csv"):
        if a["task"] != "FY":
            continue
        c = a["ticker"]
        t = a["year"]
        meta = firms.setdefault(c, dict(group=a["group"], cuts={}))
        inc = income48(root, c, a["group"])
        start = first(inc["rows"], t + "0930", t + "1228", ["revenue", "oper_cost"])[0]
        meta["cuts"][t] = [start, t + "1228"]
    return dict(
        at=now(),
        universe=firms,
        sample="原33家同行149个FY公司年，不含六只研究对象。与V4.6同一规则，按三季报日至12/28目录时间（含当日）取最近两家不同机构；不按预测内容或准度回选，缺失不替换。",
        limits="协调端串行，一公司最多4页×100条，每公司年最多2份公开PDF，间隔5.05秒，目录不足按缺报记录；403/429停止。只登记收入及来源，不外传研报。",
        hypotheses="与V4.1及原始卖方同样本比次年收入，按公司年等权，主看绝对百分比误差均值和中位数，分行业与年份；分别替换本年基数和增长倍率，并做二因素对称分摊。报告同时出现不等同独立信号。",
        model="不以本期持股的误差训练。对有卖方的样本，取同组先前已披露、其他公司且有报告的原年末Q4实绩/券商Q4和次年实绩/券商次年收入双倍率；无覆盖时取无报告同组对Q3与V4.1的双倍率。等权配对复现，反映基数误差与次年误差相关，非单独正态。Q4分母非正或实绩非正时不拼。无历史不编值。剔除公司和年份作为稳定性诊断。以同集行业窗口对照，不计股价收益。",
    )


def directory48(code, start, end, page):
    def day(s):
        return datetime.strptime(s, "%Y%m%d").date().isoformat()

    params = dict(
        industryCode="*",
        pageSize=100,
        industry="*",
        rating="*",
        pageNo=page,
        code=code[:6],
        beginTime=day(start),
        endTime=day(end),
        qType=0,
    )
    return "https://reportapi.eastmoney.com/report/list?" + urlencode(params)


def run(root):
    out = root / "public"
    with lock(out, blocking=False):
        if (out / "closed.json").exists():
            print(read(out / "closed.json"))
            return
        if not (out / "registered.json").exists():
            atomic_json(out / "registered.json", register48(root))
        universe = read(out / "registered.json")["universe"]
        fetch = client46(out)
        queue = []
        panel = {}
        for c, m in universe.items():
            begin = min(d[0] for d in m["cuts"].values())
            end = max(d[1] for d in m["cuts"].values())
            page = 1
            found = []
            urlmap = {}
            seen = {}
            total = None
            last = None
            while page <= 4:
                key = c + "-" + str(page)
                url = directory48(c, begin, end, page)
                if not fetch(key, url):
                    break
                r = read(out / (key + ".json"))
                body = r["payload"]
                total = body["TotalPage"]
                last = page
                found.extend(body["data"])
                for j in body["data"]:
                    k = j["infoCode"]
                    urlmap[k] = url
                    seen[k] = r["seen"]
                if page >= total:
                    break
                page += 1
            for t, (start, stop) in m["cuts"].items():
                complete = last is not None and last >= total
                picks = latest46(found, start, stop, c) if complete else []
                panel[c + "-" + t] = dict(
                    ticker=c,
                    origin=int(t),
                    group=m["group"],
                    start=start,
                    end=stop,
                    pages=last,
                    total=total,
                    complete=complete,
                    selected=len(picks),
                )
                for f in picks:
                    k = f["key"]
                    f.update(since=start, catalog_at=seen[k], catalog=urlmap[k])
                    queue.append(f)
            atomic_json(out / "selected.json", queue)
            atomic_json(out / "panel.json", panel)
        ok = 0
        for f in queue:
            ok += int(fetch(f["key"], f["url"], True))
        atomic_json(
            out / "closed.json",
            dict(
                at=now(),
                firms=len(universe),
                pairs=len(panel),
                reports=len(queue),
                ok=ok,
            ),
        )


def recover48(out):
    with lock(out, blocking=False):
        initial = read(out / "closed.json")
        if (out / "oversize.json").exists():
            print(read(out / "oversize.json"))
            return
        fetch = client46(out, resume_oversize=True)
        picks = read(out / "selected.json")
        done = sum(fetch(a["key"], a["url"], True) for a in picks)
        result = dict(
            initial=initial,
            at=now(),
            ok=done,
            recovered=done - initial["ok"],
            limit=36_000_000,
        )
        atomic_json(out / "oversize.json", result)
        print(result)


if __name__ == "__main__":
    if sys.argv[2:] == ["--oversize"]:
        recover48(Path(sys.argv[1]) / "public")
    else:
        run(Path(sys.argv[1]))
