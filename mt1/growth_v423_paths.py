"""读取实际保存的工作簿副本。分片端不访问文件和外网。"""

if __package__:
    from .growth_v421_sheet import evaluator


def weights(p, d):
    if p is None or d is None:
        return None
    if not (0 <= p <= 1 and 0 <= d <= 1):
        raise ValueError("条件概率不在[0,1]")
    return p, (1 - p) * d, (1 - p) * (1 - d)


def threshold(values, price, d):
    ok, late, fail = values
    non = late * d + fail * (1 - d)
    if price > max(ok, non):
        return "无解"
    if price <= min(ok, non):
        return "全部覆盖"
    ratio = (price - non) / (ok - non)
    return ("≥" if ok > non else "≤") + format(ratio, ".6%")


def solve23(cells, target):
    # 固定付费量，只反求毛利；允许解超过100%暴露不可行。
    def value(m):
        return evaluator(dict(cells, B30=m))("E7")

    lo, hi = 0, 1
    if value(lo) >= target:
        return dict(m=0, back=value(lo), feasible="下界已达")
    while hi < 4096 and value(hi) < target:
        hi *= 2
    if value(hi) < target:
        return dict(m=None, back=None, feasible="搜索上限未达")
    for _ in range(39):
        mid = (lo + hi) / 2
        if value(mid) < target:
            lo = mid
        else:
            hi = mid
    return dict(m=hi, back=value(hi), feasible="带内" if hi <= 1 else "超100%")


def calculate(x, flow=None, perpetuity=None):
    cells = x["cells"]
    cols = x["cols"]
    patches = {
        "422": dict(B2=0, B3=0),
        "优势": dict(B3=0),
        "项目": dict(B2=0),
        "按期": {},
        "延期": dict(B4=2),
        "退出": dict(B5=1),
        "仅技术": dict(B3=0, B7=0, B8=0, B9=0),
        "仅留存": dict(B3=0, B6=0, B8=0, B9=0),
        "仅规模": dict(B3=0, B6=0, B7=0, B9=0),
        "仅供应": dict(B3=0, B6=0, B7=0, B8=0),
        "短持续": dict(B3=0, B10=2),
        "长持续": dict(B3=0, B10=7),
        "全缓释": dict(B3=0, B6=1, B7=1, B8=1, B9=1, B11=1, B10=7),
        "仅去让价": dict(B3=0, B11=1, B10=7, B6=1, B7=0, B8=0, B9=0),
        "仅去延收": dict(B2=0, B3=0, B47=1),
        "仅去扩产溢价": dict(B2=0, B3=0, B48=1),
        "仅去两投入": dict(B2=0, B3=0, B47=1, B48=1),
        "无内部": dict(B35=0),
        "无蚕食": dict(B34=0),
        "无建设": dict(B32=0),
        "无研发": dict(B31=0),
        "无存量": dict(B36=0),
        "无营运": dict(B33=0),
        "折现加点": dict(B12=0.11),
        "增长加点": dict(B13=0.03),
        "毛利上界": dict(B30=1),
        "延收压力": dict(B43=-15),
        "延迟独立": dict(B4=2, B2=0),
        "失败独立": dict(B5=1, B2=0),
        "不共振延期": dict(B4=2, B11=cells["B11"] * 2),
    }
    states = {}
    for title, patch in patches.items():
        g = evaluator(dict(cells, **patch))
        result = {cells["D" + str(i)]: g("E" + str(i)) for i in range(2, 19)}
        years = [{k: g(col + str(i)) for k, col in cols.items()} for i in range(50, 57)]
        result["回本"] = next(
            (r["年"] for r in years if r["项目累计"] >= 0 and r["外收"] > 0), None
        )
        result["修正"] = str(patch)
        states[title] = dict(terminal=result, years=years)
    inverse = {
        k: solve23(cells, target)
        for k, target in [
            ("自偿", states["优势"]["terminal"]["原股本每股"]),
            ("覆盖", cells["B22"]),
        ]
    }
    return dict(code=x["code"], gm=cells["B30"], states=states, inverse=inverse)
