"""V2.11 单写端：不请求供应商，不改正式入口和归档；只续接未完成的独立研究。"""

import argparse
from pathlib import Path
from .data import atomic_json
from .research_work import read, lock
from .value_daily import ROOT
from .value_note_source import now
from .value_v211_coverage import coverage, cohort, VERSION
from .value_v211_capital import capital, comparisons
from .value_v211_forward import freeze, progress
from .value_v211_report import publish


def batch(dest, intake):
    dest, intake = dest.resolve(), intake.resolve()
    if dest.is_relative_to(ROOT) or dest.is_relative_to(intake.parent):
        raise ValueError("另用独立研究目录")
    with lock(dest, blocking=False):
        manifest = dest / "manifest.json"
        result = dest / "published.json"
        if manifest.exists():
            request = read(manifest)
            if request["intake"] != str(intake) or request["version"] != VERSION:
                raise ValueError("不可跨批续接")
            if result.exists():
                return read(result)
        elif result.exists():
            raise ValueError("已有发布，禁止覆盖")
        i = read(intake)
        if not manifest.exists():
            if i["version"] != "mt1.v2.10.1" or i["day"] != "2026-12-25":
                raise ValueError("非本轮固定母版")
            request = dict(
                version=VERSION,
                base=i["base"],
                intake=str(intake),
                registered_at=now(),
                source_cut=i["created_at"],
            )
            atomic_json(manifest, request)
        v = read(Path(request["base"]))
        source = read(Path(v["source"]) / "evidence.json")
        sellers = read(Path(v["seller_rows"]))
        ranked = read(Path(i["ranked"]))
        supp = coverage(dest, i["financial_only"], v, source, sellers)
        unions = cohort(dest, v, ranked, supp)
        results = capital(dest, v, source)
        registry = freeze(dest, v, source, ranked, sellers, results)
        comp = comparisons(dest, results)
        return publish(dest, v, supp, unions, results, comp, registry, request, source)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("intake", type=Path)
    args = p.parse_args()
    v = batch(args.dest, args.intake)
    if not (args.dest / "forward/progress.json").exists():
        progress(args.dest)
    print(v["published_at"], v["v211"])
