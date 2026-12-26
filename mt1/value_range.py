"""V2.10：仅消费已登记原件；断点按工作目录独占，最后原子发布。"""

import argparse
from pathlib import Path
from .data import atomic_json
from .research_work import lock, read
from .value_daily import ROOT
from .value_range_inputs import prepare
from .value_range_matrix import matrices
from .value_range_peers import prepare_peers
from .value_range_residual import resolve
from .value_range_report import publish


def batch(dest, intake, peers):
    dest = dest.resolve()
    if (
        dest.is_relative_to(ROOT)
        or dest.is_relative_to(intake.parent.resolve())
        or dest.is_relative_to(peers.resolve())
    ):
        raise ValueError("须另存研究目录")
    with lock(dest, blocking=False):
        request = dest / "request.json"
        spec = dict(intake=str(intake.resolve()), peers=str(peers.resolve()))
        if request.exists():
            if read(request) != spec:
                raise ValueError("另批次须独立目录")
        else:
            if (dest / "published.json").exists():
                raise ValueError("不可写其他版本")
            atomic_json(request, spec)
        result = dest / "published.json"
        if result.exists():
            return read(result)
        manifest = dest / "manifest.json"
        if manifest.exists():
            m = read(manifest)
        else:
            m = prepare(dest, intake)
            atomic_json(manifest, m)
        resolve(dest, m)
        codes = matrices(dest, m)
        prepare_peers(dest, m, peers)
        return publish(dest, m, codes)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("dest", "intake", "peers"):
        p.add_argument(key, type=Path)
    v = batch(**vars(p.parse_args()))
    print(v["version"], v["published_at"], v["summary"]["partitions"])


if __name__ == "__main__":
    main()
