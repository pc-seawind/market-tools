"""独立更正 V2.11 读本，不调用模型、数据商或原冻结写端。"""

import argparse
from pathlib import Path

from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_note_source import now
from .value_v211_coverage import FOCUS, VERSION
from .value_v211_projection import REVISION, add_capital, corrected, project_conditions


def publish(study):
    study = study.resolve()
    dest = corrected(study)
    if dest.is_relative_to(ROOT):
        raise ValueError("仅独立研究目录")
    publication = dest / "published.json"
    with lock(dest, blocking=False):
        if publication.exists():
            return dest
        view = read(study / "published.json")
        if view["version"] != VERSION:
            raise ValueError("需指定初版 V2.11 研究目录")
        manifest = dest / "manifest.json"
        if not manifest.exists():
            atomic_json(
                manifest,
                dict(
                    version=REVISION,
                    registered_at=now(),
                    parent=str(study / "published.json"),
                    parent_at=view["published_at"],
                    parent_registered_at=view["registered_at"],
                    observation_start=view["published_at"],
                ),
            )
        request = read(manifest)
        previous = read(Path(view["parent"]))["condition"]["items"]
        stamp = now()
        project_conditions(dest, study, view, previous, REVISION, stamp)
        capital = view["capital"]
        add_capital(study, capital, stamp)
        for layer in ("condition", "capital", "recheck"):
            view[layer].update(version=REVISION, published_at=stamp)
        registry = dest / "forward"
        original_events = study / "forward/events.json"
        if original_events.exists():
            atomic_json(registry / "events.json", read(original_events))
        view["observation"].update(
            visible_at=request["observation_start"], progress_registry=str(registry)
        )
        focus = view["condition"]["focus"]
        nums = focus["sensitivity"]
        text = (
            view["text"]
            + f" R2 读端更正｜重点三家{focus['cells']}格，有效{nums['valid']}、"
            f"缺{nums['missing']}、覆盖{nums['covers']}。另列七家H1资本条件，不计入原22+8。"
        )
        view["recheck"]["text"] = text
        view.update(
            **request,
            published_at=stamp,
            text=text,
            revised_codes=[*FOCUS, *capital["added_codes"]],
        )
        delta = {}
        for code in FOCUS:
            row = view["condition"]["items"][code]
            delta[code] = {
                stage: {
                    k: x[k]
                    for k in ("version", "base", "sensitivity", "cash_stress", "source")
                    if k in x
                }
                for stage, x in (("previous", row["previous"]), ("current", row))
            }
        atomic_json(
            dest / "receipt.json",
            dict(
                **request,
                published_at=stamp,
                projection=str(publication),
                focus=focus,
                changes=delta,
                diagnostic_codes=capital["diagnostic_codes"],
                added_codes=capital["added_codes"],
                added_at=capital["added_at"],
                added_receipt=capital["receipt"],
                requests=0,
                model_runs=0,
                external_delivery=False,
            ),
        )
        atomic_json(publication, view)
    return dest


def batch(study):
    from .value_v211_forward import progress

    dest = publish(study)
    if not (dest / "forward/reader/published.json").exists():
        progress(dest)
    return read(dest / "receipt.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    result = batch(parser.parse_args().study)
    print(result["projection"], result["published_at"], result["focus"])
