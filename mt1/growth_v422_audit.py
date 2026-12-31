"""从实际副本读取公式，分片扰动。"""

from .growth_v422 import DATA, jobs, dispatch, sheet, worker


def scenarios(xs, cols, results):
    for c, j in jobs(xs, cols):
        a = j["cells"]
        tests = {
            "关闭": worker.OFF,
            "默认": {},
            "研发加点": {"B34": a["B34"] + 0.01},
            "延收60": {"B11": 60},
            "重合": {"B37": 1, "B38": 1},
            "零新客市场": {"B36": 0},
            "内部全抵": {"B39": 1},
            "超额": {"B14": 20},
            "负经营": {"B16": -1},
            "零增长": {"B23": 0},
            "折现升": {"B22": 0.12},
            "非法g": {"B23": 0.1},
            "非法回报": {"B24": 0.01},
            "平价回报": {"B24": 0.11},
            "提价": {"B31": a["B31"] + 0.05},
            "零税": {"B25": 0},
            "加股": {"B19": a["B19"] * 1.1},
            "性能翻倍": {"B29": a["B29"] * 2},
            "停换代": {"B7": 0},
            "容量减半": {"E56": a["E56"] / 2},
        }
        for path, z in results[c]["inverse"].items():
            if z:
                tests[path] = {"B14": z["s"], "B15": z["p"], "B16": z["delta"]}
        yield c, dict(cells=a, scenarios=tests)


def audit(xs, cols, results):
    return dispatch(
        DATA,
        "audit",
        sheet,
        scenarios(xs, cols, results),
        version="mt1.growth.4.22.0.audit",
    )
