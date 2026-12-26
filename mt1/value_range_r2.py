"""V2.10 R2：只重算山推的两个原期末组合。其余路径、原件均按 R1 寻址。"""

import argparse
import csv
from pathlib import Path

from . import value_joint_model, value_panel_model, value_range_model
from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_outlook import compute
from .value_range_debt import quoted
from .value_range_evidence import VERSION
from .value_range_export import condition_rows
from .value_range_inputs import index_limit, put, segment, segment_header
from .value_range_matrix import cash_stress, matrix_summary, project
from .value_range_report import condition, csv_rows, report_files

SHANTUI = "000680.SZ"
WANHUA = "600309.SH"
HONGXUN = "603015.SH"
CHANGES = (SHANTUI, WANHUA, HONGXUN)


def revise_segment(dest, item, old, jobs):
    note = read(Path(item["workpaper"]))
    doc = note["document"]
    profile = segment(SHANTUI, note, None)
    ck = read(Path(item["checks"]))
    ck["base"]["facts"].update(profile=profile, model_version=VERSION)
    for key, row in old["values"].items():
        original = read(Path(row["inputs"]))["facts"]["issuer"]
        put(dest, key, dict(original, profile=profile, model_version=VERSION))
    compute(
        dest / "models",
        list(old["values"]),
        extension=value_panel_model,
        layers=(value_joint_model, value_range_model),
    )
    values = {k: project(dest, k, jobs[k], None) for k in old["values"]}
    first = next(iter(values.values()))
    path = read(Path(first["result"]))["extension"]["cases"]["基"]["path"]
    pct = profile["yoy_pct"]
    update = dict(
        header=segment_header(SHANTUI, doc),
        row=note["proof"]["lines"]["segment"],
        cross=quoted(doc, [(20, n) for n in (41, 42, 43, 45, 46, 47, 52, 53)]),
        column="营业收入比上年同期增减（%）",
        yoy_pct=pct,
        tilt=path["tilt"],
        mix_effect=[r["mix_effect"] for r in path["rows"]],
        text=f"主机收入同比 {pct:.2f}%（中报p20:53、p21:11–17/30，百分号在列头）；分部增速倍率 {path['tilt']:.8f}，首期利润率结构影响 {path['rows'][0]['mix_effect']:+.8f}。",
    )
    ck["segment_update"] = update
    item.update(segment_update=update, text=item["text"] + "；" + update["text"])
    return dict(old, values=values, segment_update=update, **matrix_summary(values)), ck


def revise_cash(data):
    for row in data["values"].values():
        tests = row["tests"]
        del tests["不认剩余现等"]
        tests.update(cash_stress(row["price"], tests["基档"]["value"], row["paths"]))


def revise_index(item, data):
    ck = read(Path(item["checks"]))
    limit = index_limit(ck["action"]["document"], ck["cut"])
    ck["index_limit"] = data["index_limit"] = item["index_limit"] = limit
    item["gaps"].append(limit["text"])
    item["text"] += "；" + limit["text"]
    return ck


def comparison(old, new):
    def cell(z):
        return dict(
            tests=z["tests"],
            reverse=z["cases"]["基"]["reverse"],
            grid=z["grid"],
            result=z["result"],
        )

    return {
        key: dict(before=cell(old["values"][key]), after=cell(row))
        for key, row in new["values"].items()
    }


def publish(parent, dest, m):
    view = read(parent / "published.json")
    revision = {}
    for c in CHANGES:
        name = c + ".json"
        source = Path(view["condition"]["items"][c]["source"])
        data = read(source)
        item = view["recheck"]["items"][c]
        ck = None
        if c == SHANTUI:
            data, ck = revise_segment(dest, item, data, m["jobs"])
        elif c == WANHUA:
            revise_cash(data)
        else:
            ck = revise_index(item, data)
        if ck is not None:
            item["checks"] = str(dest / "checks" / name)
            atomic_json(Path(item["checks"]), ck)
        item.update(version=VERSION, reviewed_at=now())
        data.update(version=VERSION, previous=str(source))
        atomic_json(dest / "matrix" / name, data)
        revised = condition(dest, c)
        if c == WANHUA:
            item.update(cash_stress=revised["cash_stress"])
        view["condition"]["items"][c] = revised
        revision[c] = comparison(read(source), data)
    registered = now()
    message = "V2.10 R2：山推主机同比按列头修正；万华仅拆余现压力，不增加组合；弘讯公告索引未穷尽。"
    view.update(
        parent=str(parent),
        parent_at=view["published_at"],
        parent_registered_at=view["registered_at"],
        version=VERSION,
        registered_at=registered,
        text=message + view["text"],
        revised_codes=list(CHANGES),
    )
    view["recheck"]["text"] = view["text"]
    with (parent / "register.csv").open(encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    report_files(
        dest,
        view,
        [
            dict(r, conditional_only=r["protected"], historical=r["history"])
            for r in rows
            if r["code"] in CHANGES
        ],
        retained=[r for r in rows if r["code"] not in CHANGES],
    )
    prices = condition_rows(view)
    csv_rows(dest / "conditions.csv", prices)
    receipt = dict(
        version=VERSION,
        started_at=m["started_at"],
        registered_at=registered,
        previous=view["parent_at"],
        requests=0,
        index_limit=view["condition"]["items"][HONGXUN]["index_limit"],
        segment_update=view["condition"]["items"][SHANTUI]["segment_update"],
        combos=len(prices),
        valid=sum(r["有效"] for r in prices),
        invalid=sum(r["无效"] for r in prices),
        changes=revision,
        shards={
            key: read(dest / "models/results" / (key + ".json"))["host"]
            for key in m["jobs"]
        },
    )
    stamp = now()
    view["published_at"] = receipt["published_at"] = stamp
    for k in ("recheck", "condition"):
        view[k].update(version=VERSION, published_at=stamp)
    atomic_json(dest / "delta.json", receipt)
    atomic_json(dest / "published.json", view)
    return view


def batch(parent, dest):
    parent, dest = parent.resolve(), dest.resolve()
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(parent)
        or parent.is_relative_to(dest)
    ):
        raise ValueError("修订目录必须独立")
    with lock(dest, blocking=False):
        manifest = dest / "manifest.json"
        result = dest / "published.json"
        if manifest.exists():
            m = read(manifest)
            if m["version"] != VERSION or m["parent"] != str(parent):
                raise ValueError("非同一增量批次")
            if result.exists():
                return read(result)
        else:
            old = read(parent / "manifest.json")
            if old["version"] != "mt1.v2.10.0" or result.exists():
                raise ValueError("须基于 V2.10 R1 独立修订")
            jobs = {k: v for k, v in old["jobs"].items() if v["issuer"] == SHANTUI}
            m = dict(
                old,
                version=VERSION,
                parent=str(parent),
                parent_at=read(parent / "published.json")["published_at"],
                jobs=jobs,
                parent_registered_at=old["registered_at"],
                registered_at=now(),
                started_at=now(),
                revised_codes=list(CHANGES),
            )
            atomic_json(manifest, m)
        return publish(parent, dest, m)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument("dest", type=Path)
    v = batch(**vars(parser.parse_args()))
    print(v["version"], v["published_at"], v["revised_codes"])
