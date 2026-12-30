from . import growth_v419_cases as cases
from .growth_v418 import dispatch, read
from .growth_v418_collect import CODES, ROOT
from . import growth_v418_r2_worker as prior, growth_v419_worker as worker
from .growth_v419_collect import dest, root


def jobs():
    panel = read(ROOT / "panel.json")
    for c in CODES:
        r2 = ROOT / "r2"
        x = read(r2 / "inputs" / f"{c}.json")["facts"]
        r = read(r2 / "results" / f"{c}.json")
        mix = panel["jobs"][c]["p"]
        if c == "000933.SZ":
            mix.update(al=0.6878, coal=0.1263)
        keys = "origin cut last_clock anchor target h metric actual flat season last".split()
        tests = [
            {k: v[k] for k in keys} for v in r["tests"] if v["metric"] in ("op", "cash")
        ]
        yield (
            c,
            dict(
                hist=x["hist"],
                al=x["al"],
                a=x["a"],
                params=r["params"],
                states=r["states"],
                tests=tests,
                mix=mix,
                months=read(dest / "months.json"),
                bits=read(dest / "bits.json"),
            ),
        )


def branches():
    for c in CODES:
        x = read(root / "six/inputs" / f"{c}.json")["facts"]
        r = read(root / "six/results" / f"{c}.json")
        args = {k: x[k] for k in ("a", "hist", "al", "params", "mix")}
        if c == "001309.SZ":
            args.update(
                old_params=x["states"][-1],
                old_anchor=x["hist"][-3],
                old_signal=r["signals"][-2],
            )
        yield c, dict(signal=r["signals"][-1], **args)


if __name__ == "__main__":
    dispatch(root, "six", prior, jobs(), layers=(worker,), version="growth.v4.19")

    dispatch(
        root,
        "cases",
        prior,
        branches(),
        layers=(worker, cases),
        version="growth.v4.19.cases",
    )
