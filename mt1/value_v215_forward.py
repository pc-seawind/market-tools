"""V2.15 研究投影；只读原观察登记与可见行情，不写正式队列。"""

from collections import Counter, defaultdict
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_v213 import table
from .value_v213_forward import attach, snapshot
from .value_v215_market import VERSION


def disclosure_tail(view):
    import pyarrow.parquet as pq

    selected = set(view["observation"]["items"])
    result = {}
    for api in ("income", "balancesheet", "cashflow", "fina_indicator", "forecast"):
        p = Path.home() / ".homespace/data/market-tools" / api / (api + ".parquet")
        src = pq.ParquetFile(p)
        fields = [
            k for k in ["ts_code", "end_date", "ann_date"] if k in src.schema.names
        ]
        rows = [
            x for x in src.read(columns=fields).to_pylist() if x["ts_code"] in selected
        ]
        result[api] = dict(
            source=str(p),
            rows=len(rows),
            issuers=len({r["ts_code"] for r in rows}),
            period=max((str(r["end_date"]) for r in rows), default=None),
            announced=max(
                (str(r["ann_date"]) for r in rows if r.get("ann_date")), default=None
            ),
            target=[r for r in rows if str(r["end_date"]) >= "20261231"],
            read_at=now(),
        )
    return result


def label(row):
    return "/".join(
        f"{float(row[k]):.4f}" if row[k] else row["reason"] or "—"
        for k in ("基档", "联合", "专项联合")
    )


def project(view, folder, manifest):
    msg = f"{VERSION} 12/25价事后研究｜原13家条件、9家仅财务试算或迁移，共34组，不进入原可比；补查75家。保留原分层及名次。"
    view.update(text=msg, summary=manifest, version=VERSION, model_version=VERSION)
    for name in ("capital", "condition", "recheck"):
        view[name].update(version=VERSION, text=msg)
    for sec in (view, view["capital"], view["condition"], view["recheck"]):
        for it in sec["items"].values():
            it.update(
                version=VERSION, text=VERSION + " 沿用｜" + it["text"].split(" ", 1)[1]
            )
    for row in table(folder / "quarter.csv"):
        obj = view["recheck"]["items"][row["code"]]
        obj["review"]["evidence_v215"] = row
        status = row["status"]
        if row.get("doc"):
            status += f" {row['doc']}；合并9M/单季归母 {row['cells_n_income_attr_p']}/{row['q3_n_income_attr_p']}元，{row['q3_basis']}"
            if row["conflict"]:
                status += "；冲突 " + row["conflict"]
        obj.update(
            text=f"{VERSION} {row['name']} 仅财务｜仅补证；{status}。{row['gap']}；下查{row['next']}"
        )
        if "supplement" in obj:
            obj["text"] += "；既有补证：" + obj["supplement"]["text"]
    groups = defaultdict(list)
    for r in table(folder / "windows.csv"):
        groups[r["code"]].append(r)
    for c, windows in groups.items():
        obj = view["capital"]["items"][c]
        obj["comparison"] = windows
        if "缓存短段" in obj["text"]:
            obj["prior_r2"] = {
                k: obj.pop(k) for k in ("trial", "trials", "joint", "text")
            }
            obj["prior_r2"]["text"] = obj["prior_r2"]["text"].split("｜", 1)[1]
            note = obj["prior_r2"]["text"].split("；缓存短段")[0].split(c + " ")[-1]
            obj["source"] = str(folder / "windows.csv")
            obj["text"] = (
                f"{VERSION} {windows[0]['layer']}，仅财务｜{note}；基档/联合/专项联合："
                + "；".join(
                    f"{r['period']}{'日' if r['method'] == '全窗' else '周'}({r['n']}) "
                    + label(r)
                    for r in windows
                )
            )
            if c == "688818.SH":
                obj["text"] += "；上市不足，四个完整窗均缺"
            if c == "000737.SZ":
                obj["text"] += "；12/10募集专户余额不等于9月底可用现金，未直接扣减"
        elif any(r["sample"] != "完整" for r in windows):
            obj["text"] += "；原序列按实际样本，非满窗：" + "、".join(
                dict.fromkeys(
                    r["period"] + r["sample"] for r in windows if r["sample"] != "完整"
                )
            )
    for c, text in [
        (
            "000419.SZ",
            "长沙银行三季报：通程控股123,321,299股，期末质押0；非集团持股。收回拆出净额再投仅条件。",
        ),
        (
            "600210.SH",
            "拆分旧500万、450万收回和新950万实付三条现金腿，均未见对应流水。",
        ),
    ]:
        obj = view["capital"]["items"][c]
        rows = [r for r in table(folder / "exit.csv") if r["code"] == c]
        obj["exit"] = dict(
            source=str(folder / "exit.csv"),
            proof=str(folder / "proof.json.gz"),
            rows=rows,
        )
        obj["text"] += "；" + text + f"退出分支{len(rows)}条（含旧格引用），非到账。"
    return view


def publish(root, *, initial=False, append=(), clearances=()):
    folder = root / "forward"
    if root.resolve().is_relative_to(ROOT):
        raise ValueError("须用独立研究目录")
    with lock(folder, blocking=False):
        target = root / "published.json"
        if initial:
            manifest = read(root / "annex/summary.json")
            if manifest["version"] != VERSION or target.exists():
                raise ValueError("V2.15 初版只建一次")
            src = Path(manifest["parent"])
            view = project(read(src), root / "annex", manifest)
        else:
            src = target
            target = folder / "reader/published.json"
            view = read(src)
            if view["version"] != VERSION:
                raise ValueError("仅续接V2.15")
            extra = root / "supplement/review.json"
            if extra.exists():
                target = folder / "corrected/published.json"
                amend = read(extra)
                obj = view["recheck"]["items"]["000779.SZ"]
                evidence = obj["review"]["evidence_v215"]
                evidence.update({"q3_" + k: v for k, v in amend["correction"].items()})
                evidence.update(q3_n_cashflow_act=None, q3_c_pay_acq_const_fiolta=None)
                obj["text"] = obj["text"].replace(
                    "9M减原H1，未见重述信号",
                    "扫描p2单季：会计差错更正；上年收入、归母同值，单季ROE 0.61%→0.63%、9M 4.03%→4.06%；不倒挤单季现金流",
                )
                view["summary"]["amended_at"] = amend["observed_at"]
                for c, entry in amend["capital"].items():
                    obj = view["capital"]["items"][c]
                    obj["supplement"] = entry
                    obj["text"] += "；" + entry["text"]
                cross = root / "supplement/reconciliation.json"
                if cross.exists():
                    target = folder / "final/published.json"
                    rec = read(cross)
                    view["summary"]["reconciliation_at"] = rec["at"]
                    item = view["recheck"]["items"][rec["code"]]
                    item["review"]["evidence_v215"].update(rec["legs"])
                    item["text"] += (
                        f"；跨行恢复后同列排除长期借款及债券空栏，含长期应付债{rec['legs']['debt_with_long']}元，非空栏报零。"
                    )
                    for row in table(root / "supplement/direct.csv"):
                        obj = view["recheck"]["items"][row["code"]]
                        obj["review"]["direct"] = row
                        if row["unit"] != "元":
                            obj["text"] += (
                                f"；摘要单季收入/归母{row['revenue']}/{row['n_income_attr_p']}{row['unit']}，对倒挤差{row['revenue_yuan_difference']}/{row['n_income_attr_p_yuan_difference']}元；两值并列。"
                            )
        view.update(reader=True, parent=str(src), parent_at=view["published_at"])
        tail = disclosure_tail(view)
        version = VERSION
        progress = snapshot(view, folder, append, clearances=clearances)
        s = progress["summary"]
        s["disclosures"] = tail
        s.update(
            version=version,
            metrics_n=sum(m["n"] for m in s["metrics"]),
            mape_n=sum(m["mape_n"] for m in s["metrics"]),
            vintage=Counter(
                e["vintage"] for r in progress["items"].values() for e in r["errors"]
            ),
        )
        attach(view, progress)
        obs = view["observation"]
        obs["version"] = version
        for item in obs["items"].values():
            item.update(
                version=version, text=item["text"].replace("mt1.v2.13.0", version, 1)
            )
        view["recheck"]["text"] = view["recheck"]["text"].replace(
            "mt1.v2.13.0", version
        )
        stamp = now()
        s["published_at"] = stamp
        view["summary"].update(published_at=stamp, observation=s)
        for section in (view, obs, view["capital"], view["condition"], view["recheck"]):
            section["published_at"] = stamp
            for obj in section["items"].values():
                obj["published_at"] = stamp
        atomic_json(folder / "history" / (stamp + ".json"), progress)
        atomic_json(folder / "progress.json", progress)
        atomic_json(target, view)
        return s


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--initial", action="store_true")
    cli.add_argument("--append", type=Path)
    cli.add_argument("--clearances", type=Path)
    args = cli.parse_args()
    print(
        publish(
            args.root,
            initial=args.initial,
            append=read(args.append) if args.append else (),
            clearances=read(args.clearances) if args.clearances else (),
        )
    )
