"""与 V421 的公式解释器一起发送。先封存正推，反解只动三项。"""

# 分片 runner 将解释器源码拼在本模块之前，本地导入则走包。
if __package__:
    from .growth_v421_sheet import evaluator

OFF = dict(B2=0, B3=0, B4=0, B5=0, B6=0)
CASES = {
    "关闭": OFF,
    "演进": {},
    "突破": dict(B7=1.5, B8=0, B9=1.25, B10=1.3, B11=0, B12=0.5, B13=0.02),
    "挤压": dict(B7=0.8, B9=0.7, B10=0.65, B11=30, B12=2, B13=-0.02),
    "延迟": dict(B8=2, B11=60),
    **{
        name: {**OFF, "B" + str(i): 1}
        for i, name in enumerate(["代际", "市场", "竞争", "投入", "终值"], 2)
    },
}
PATHS = {"原量": (1, 1), "溢价": (0.9, 1.1), "抢量": (1.35, 0.95), "满载": (10, 1)}


def calculate(x, flow=None, perpetuity=None):
    cells = x["cells"]

    def run(patch):
        get = evaluator({**cells, **patch})
        rows = [
            {k: get(c + str(i)) for k, c in x["cols"].items()} for i in range(50, 57)
        ]
        return dict(
            value=get("B40"),
            tv=get("B41"),
            gap=get("B42"),
            issue=get("B43"),
            diluted=get("B44"),
            rows=rows,
        )

    extra = x.get("extra")
    cases = {} if extra else {k: run(p) for k, p in CASES.items()}
    inverse = {}
    for key, (s, p) in (extra or PATHS).items():
        patch = dict(B14=s, B15=p)

        def diff(m):
            return evaluator({**cells, **patch, "B16": m})("B40") - cells["B17"]

        # 固定量价及投入；税后利润连续严格递增，终值同向。
        lo, hi = -2.0, 2.0
        if diff(lo) > 0 or diff(hi) < 0:
            inverse[key] = None
            continue
        for _ in range(39):
            mid = (lo + hi) / 2
            if diff(mid) < 0:
                lo = mid
            else:
                hi = mid
        inverse[key] = dict(s=s, p=p, delta=mid, **run({**patch, "B16": mid}))
    return dict(code=x["code"], cases=cases, inverse=inverse)
