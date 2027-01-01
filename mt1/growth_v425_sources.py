"""V4.25 协调端。仅 collect 联网，登记时保留版本和逐行出处。"""

import csv
import json
import subprocess
from .growth_v424_sources import (
    ROOT as ARCHIVE,
    DOC as PREV,
    OLD as OLD,
    FREEZE,
    table,
    lock,
    read,
    EXTRA,
    FIELDS,
    URL,
)
from .data import atomic_json
from .value_evidence import fetch
from .value_note_source import now

DOC = PREV.parent / "growth-v425"
ROOT = ARCHIVE.parent / DOC.name
VERSION = "mt1.v4.25.0"
BAL = "contract_liab,adv_receipts,contract_assets,cip,cip_total,fix_assets,fix_assets_total,r_and_d"
INC = "invest_income,fv_value_chg_gain,asset_disp_income,oth_income"


def save(name, data):
    rows = list(data)
    path = DOC / (name + ".csv")
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f, dict.fromkeys(k for r in rows for k in r), lineterminator="\n"
        )
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def plan():
    new = {r["code"] for r in table(DOC / "名单.csv")}
    train = {
        r["code"]
        for r in table(PREV / "名单.csv")
        if not r["reason"] and r["layer"] == "原库"
    }
    for typ in ("1", "4"):
        for c in sorted(new | train):
            for api in EXTRA:
                fields = []
                if c in new:
                    fields.extend([FIELDS[api], EXTRA[api]])
                if api == "balancesheet":
                    fields.append(BAL)
                if api == "income":
                    fields.append(INC)
                if fields:
                    yield (
                        f"{c}-{typ}-{api}",
                        api,
                        dict(
                            ts_code=c,
                            report_type=typ,
                            start_date="20110101",
                            end_date=FREEZE,
                            fields="ts_code,end_date,report_type,ann_date,f_ann_date,"
                            + ",".join(fields),
                        ),
                    )


def pages25(online):
    for key, api, first in plan():
        for ix in range(4):
            params = (
                first if ix == 0 else dict(first, offset=str(ix * 100), limit="100")
            )
            page = ROOT / "source" / (key + (f"-{ix}" if ix else "") + ".json")
            if online and not page.exists():
                try:
                    d = fetch(page, api, **params)
                except (RuntimeError, subprocess.TimeoutExpired) as e:
                    atomic_json(
                        ROOT / "errors" / (now() + ".json"),
                        dict(key=key, at=now(), error=type(e).__name__, params=params),
                    )
                    raise
                print(
                    page.name,
                    len(d["rows"]),
                    d["has_more"],
                    d["fetched_at"],
                    flush=True,
                )
            else:
                d = read(page)
            yield page, d, api, params
            if not d["has_more"]:
                break
        else:
            raise ValueError("超出分片页数上限：" + key)


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        for _ in pages25(True):
            pass


def register():
    pages, versions = [], []
    for p, d, api, params in pages25(False):
        meta = dict(
            api=api,
            request=d["request_id"],
            seen=d["fetched_at"],
            url=f"https://tushare.pro/document/2?doc_id={URL[api]}",
        )
        pages.append(
            dict(
                **meta,
                path=str(p.relative_to(ROOT)),
                params=json.dumps(params),
                fields=",".join(d["fields"]),
                n=len(d["rows"]),
                more=d["has_more"],
            )
        )
        for i, r in enumerate(d["rows"], 1):
            end = r["end_date"]
            if not end.endswith("1231") or not "2011" <= end[:4] <= "2025":
                continue
            ann, real = r["ann_date"], r["f_ann_date"]
            versions.append(
                dict(
                    id=f"425:{len(versions) + 2}",
                    code=r["ts_code"],
                    year=end[:4],
                    end=end,
                    typ=r["report_type"],
                    ann=ann,
                    actual=real,
                    clock=max(ann, real or ann) if ann else None,
                    row=i,
                    unit="CNY",
                    **meta,
                    **{k: r[k] for k in d["fields"][5:]},
                )
            )
    save("请求", pages)
    save("原始版本", versions)
