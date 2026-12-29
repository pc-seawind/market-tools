"""V4.6 公告时点的公开研报目录；只保留最新两家，不以预测大小/事后误差选件。"""

from datetime import datetime
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from .data import atomic_json
from .research_work import lock, read
from .value_note_source import now
from .growth_v34 import first

VERSION = "mt1.growth.4.6"


def latest46(items, since, cut, c):
    seen = set()
    selection = []
    for r in sorted(
        items, key=lambda a: (a["publishDate"], a["infoCode"]), reverse=True
    ):
        day = r["publishDate"][:10].replace("-", "")
        key = r["orgCode"] or r["orgSName"]
        if (
            not since <= day <= cut
            or not key
            or key in seen
            or r["stockCode"] != c[:6]
            or not re.fullmatch("AP[0-9]+", r["infoCode"])
        ):
            continue
        seen.add(key)
        selection.append(
            dict(
                ticker=c,
                origin=int(cut[:4]),
                date=day,
                org=key,
                broker=r["orgSName"],
                key=r["infoCode"],
                url="https://pdf.dfcfw.com/pdf/H3_" + r["infoCode"] + "_1.pdf",
                title=r["title"],
            )
        )
        if len(selection) == 2:
            break
    return selection


def origin46(root, out):
    rows = read(root / "run/inputs.json")["cash"]
    plan = {}
    for a in rows:
        if (
            not a["held"]
            or a["task"] != "FY"
            or a["year"] < 2020
            or (a["year"] != 2026 and not a["date"])
        ):
            continue
        code, t = a["id"], a["year"]
        cut = f"{t}1228"
        history = read(root.parent / "growth-v31/history" / (code + "-income.json"))[
            "rows"
        ]
        start = first(history, f"{t}0930", cut, ["revenue", "oper_cost"])[0]
        params = dict(
            industryCode="*",
            pageSize=100,
            industry="*",
            rating="*",
            pageNo=1,
            code=code[:6],
            beginTime=datetime.strptime(start, "%Y%m%d").date().isoformat(),
            endTime=f"{t}-12-28",
            qType=0,
        )
        plan[f"{code}-{t}"] = dict(
            code=code,
            since=start,
            cut=cut,
            url="https://reportapi.eastmoney.com/report/list?" + urlencode(params),
        )
    atomic_json(
        out / "registered.json",
        dict(
            at=now(),
            version=VERSION,
            plan=plan,
            unit="人民币元",
            scope="原FY持股有标签公司年23和本期6；已查看兆易24目录，未按结果选取。以目录发布时间排序，限三季报日到12月28日；每股每年最近两家不同机构，同一机构取最后一份。无可用数字不补位。",
            test="仅同集，比较B×V4.1、B×V4.3、原始卖方次年收入、B×同机构跨年倍率与次年实绩，分列本年基数和增长。金额双机构取算术均值。原现金事件不改。晚到原件不可冒充当年实盘信息。",
            limit="29页及不超过58份PDF；协调端串行，间隔至少5秒，仅公开入口，失败不盲重试，原件本地不外发。",
        ),
    )


def client46(out, *, resume_oversize=False):
    log = out / "requests.jsonl"
    attempted = (
        {json.loads(r)["key"] for r in log.read_text().splitlines()}
        if log.exists()
        else set()
    )

    oversize = set()
    if resume_oversize:
        # 单独恢复首轮确实返回 curl 63 的公开 PDF；最多补一次，仍有字节/时限边界。
        attempts = [json.loads(r) for r in log.read_text().splitlines()]
        oversize = {
            (r["key"], r["url"])
            for r in attempts
            if r["rc"] == 63
            and r["status"] == "200"
            and sum(q["key"] == r["key"] for q in attempts) == 1
        }

    def fetch(key, url, pdf=False):
        dst = out / (key + (".pdf" if pdf else ".json"))
        if dst.exists():
            return True
        extra = pdf and (key, url) in oversize
        if key in attempted and not extra:
            return False
        if extra:
            oversize.remove((key, url))
        limit = 36_000_000 if extra else 12_000_000
        time.sleep(5.05)
        started = now()
        tmp = out / (key + ".part")
        req = subprocess.run(
            [
                "curl",
                "--silent",
                "--show-error",
                "--max-time",
                "16",
                "--max-filesize",
                str(limit),
                "--write-out",
                "%{http_code}",
                "--output",
                str(tmp),
                url,
            ],
            capture_output=True,
            text=True,
            timeout=21,
        )
        ok = False
        status = req.stdout
        at = now()
        if req.returncode == 0 and status == "200":
            if pdf:
                with tmp.open("rb") as f:
                    ok = f.read(5) == b"%PDF-"
                if ok:
                    tmp.replace(dst)
            else:
                try:
                    value = json.loads(tmp.read_bytes())
                except (UnicodeError, json.JSONDecodeError):
                    status = "non-JSON"
                else:
                    if isinstance(value, dict) and isinstance(value.get("data"), list):
                        atomic_json(dst, dict(url=url, seen=at, payload=value))
                        tmp.unlink()
                        ok = True
        with log.open("a") as fp:
            fp.write(
                json.dumps(
                    dict(
                        key=key,
                        at=at,
                        started=started,
                        ok=ok,
                        status=status,
                        rc=req.returncode,
                        byte_limit=limit,
                        error=req.stderr[:240],
                        url=url,
                    ),
                    ensure_ascii=False,
                )
                + "\n"
            )
        attempted.add(key)
        if status in ("403", "429"):
            raise RuntimeError("供应商限制，停止请求")
        print(key, status, ok, flush=True)
        return ok

    return fetch


def collect46(root):
    out = root / "evidence"
    with lock(out, blocking=False):
        if not (out / "registered.json").exists():
            origin46(root, out)
        reg = read(out / "registered.json")
        fetch = client46(out)
        selected = []
        for key, m in reg["plan"].items():
            if not fetch(key, m["url"]):
                continue
            idx = read(out / (key + ".json"))
            picks = latest46(idx["payload"]["data"], m["since"], m["cut"], m["code"])
            for a in picks:
                a.update(
                    catalog_at=idx["seen"],
                    since=m["since"],
                    pages=idx["payload"]["TotalPage"],
                )
                if fetch(a["key"], a["url"], True):
                    p = out / (a["key"] + ".pdf")
                    text = p.with_suffix(".txt")
                    if not text.exists():
                        subprocess.run(
                            ["pdftotext", "-layout", str(p), str(text)],
                            timeout=15,
                            check=True,
                        )
            selected.extend(picks)
            atomic_json(out / "selected.json", selected)
        print("目录", len(reg["plan"]), "入选", len(selected))


if __name__ == "__main__":
    collect46(Path(sys.argv[1]))
