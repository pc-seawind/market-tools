"""单写限速补缺；已有成功页直接登记，不重启旧任务。"""

import json
import subprocess
import sys

from .growth_v430_sources import ROOT, CUT, read, codes, save, lock, fetch
from .growth_v427_collect import FIELDS, EXTRA, INC, BAL, atomic_json, now

ADDITIONS = dict(
    income=INC + ",n_income_attr_p,n_income,total_profit,ebit,int_exp",
    balancesheet=BAL + ",st_borr,lt_borr,bond_payable,non_cur_liab_due_1y,minority_int,"
    "total_hldr_eqy_exc_min_int,lease_liab,total_share",
    cashflow="c_recp_borrow,proc_issue_bonds,c_prepay_amt_borr,c_recp_cap_contrib,"
    "incl_cash_rec_saims,c_pay_dist_dpcp_int_exp,n_cash_flows_fnc_act,"
    "n_incr_cash_cash_equ,n_cashflow_inv_act,cash_equ_beg_period,cash_equ_end_period",
)


def plan():
    for c in codes():
        for t in ("1", "4"):
            for a in FIELDS:
                yield (
                    f"{c}-{t}-{a}",
                    a,
                    dict(
                        ts_code=c,
                        report_type=t,
                        start_date="20110101",
                        end_date=CUT,
                        fields="ts_code,end_date,report_type,ann_date,f_ann_date,"
                        + ",".join([FIELDS[a], EXTRA[a], ADDITIONS[a]]),
                    ),
                )
        yield (
            "div-" + c,
            "dividend",
            dict(
                ts_code=c,
                fields="ts_code,end_date,ann_date,div_proc,stk_div,cash_div_tax,"
                "record_date,ex_date,pay_date,imp_ann_date",
            ),
        )


def pages(requests, online):
    for key, api, params in requests:
        offset = 0
        for i in range(4):
            path = ROOT / "source" / f"{key}-{i}.json"
            if i:
                params.update(offset=str(offset), limit="1000")
            if online and not path.exists():
                try:
                    d = fetch(path, api, **params)
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    atomic_json(
                        ROOT / "errors" / (now() + ".json"),
                        dict(api=api, page=path.name, error=type(exc).__name__),
                    )
                    raise
                print(path.name, len(d["rows"]), d["fetched_at"], flush=True)
            else:
                d = read(path)
            yield path, d
            if not d["has_more"]:
                break
            offset += len(d["rows"])
        else:
            raise ValueError("超出四页 " + key)


def receipt(p, d):
    return dict(
        page=str(p.relative_to(ROOT.parent)),
        request=d["request_id"],
        api=d["api"],
        url="https://api.tushare.pro",
        params=json.dumps(d["params"]),
        fields=",".join(d["fields"]),
        n=len(d["rows"]),
        more=d["has_more"],
        seen=d["fetched_at"],
    )


def register():
    req, raw, div = [], [], []
    for p, d in pages(plan(), False):
        req.append(receipt(p, d))
        a = d["api"]
        for i, r in enumerate(d["rows"], 1):
            source = dict(request=d["request_id"], row=i, api=a)
            if a == "dividend":
                div.append(dict(**source, **r))
            else:
                ann = r["ann_date"]
                raw.append(
                    dict(
                        ref="F" + str(len(raw) + 2),
                        **source,
                        clock=max(ann, r["f_ann_date"] or ann, r["end_date"])
                        if ann
                        else "",
                        **r,
                    )
                )
    save("请求", req)
    save("原行", raw)
    save("权益", div)
    print(len(req), len(raw), len(div))


if __name__ == "__main__":
    with lock(ROOT, blocking=False):
        if sys.argv[1] == "collect":
            print(sum(1 for _ in pages(plan(), True)))
        elif sys.argv[1] == "register":
            register()
