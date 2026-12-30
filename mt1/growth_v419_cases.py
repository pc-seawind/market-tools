"""额外机制分支。不写主分片，不参与历史参数选择。"""

if __package__:
    from .growth_v419_worker import project, value


def calculate(x, flow=None, perpetuity=None):
    cases = {}
    a = x["hist"][-1]
    f = x["signal"]
    mix = x["mix"]
    if x["al"]:
        # 国内11月汽车/水泥与原铝同比，绝不把海外增量与中国净进口相加。
        cases["十一月弱需求"] = dict(f, d=(-0.127 - 0.119) / 2, s=-0.006)
        cases["海外复产兑现"] = dict(f, d=0.021, s=0.05)
    else:
        # 按单机含量恒定作上下界。不将手机、PC出货台数与服务器直接相加。
        cases["消费端"] = dict(f, d=(-0.2 - 0.201) / 2)
        cases["全暴露服务器"] = dict(f, d=0.307)
        for v in cases.values():
            v["c"] = v["d"] - v["s"]
    rows = []
    for label, signal in cases.items():
        path = project(a, x["params"], x["al"], 8107, signal, mix=mix)
        val = value(path, x["a"], False, "fade")
        rows.extend(
            dict(label=label, v=val["v"], d=signal["d"], s=signal["s"], **v)
            for v in path
        )
    review = []
    if x["code"] == "001309.SZ":
        review = project(x["old_anchor"], x["old_params"], {}, 8105, x["old_signal"])
    return dict(code=x["code"], rows=rows, review=review)
