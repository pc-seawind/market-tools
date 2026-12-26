"""V2.5 巨潮中报原件单写端。独立于行情/财务供应商；一次只发一个请求。"""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import time

from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .data import atomic_json
from .research_work import read
from .review_time import CN

QUERY = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
STATIC = "https://static.cninfo.com.cn/"
DAY = "2026-12-25"


def now():
    return datetime.now(CN).isoformat()


class Pause(Exception):
    """本片结束，下次原地续接。"""


class Issue(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def order(rows):
    # 只排取证队列，不改变研究分配。行业轮转，先前未核的新股优先。
    counts = {}

    def key(row):
        k = row["industry"]
        n = counts.get(k, 0)
        counts[k] = n + 1
        return n

    return sorted(sorted(rows, key=lambda x: not x["has_forecast"]), key=key)


REVISED = re.compile("修订|更新|更正|补充|修正")


def select(code, rows):
    candidates, notices = [], []
    for r in rows:
        if r["secCode"] != code[:6]:
            continue
        title = re.sub(r"\s+|<[^>]+>", "", r["announcementTitle"])
        m = re.fullmatch(r"finalpage/(2026-\d\d-\d\d)/(\d+)\.pdf", r["adjunctUrl"], re.I)
        if not m or "2026年半年度报告" not in title or re.search("摘要|英文|取消|审计报告", title):
            continue
        rec = dict(
            title=title,
            ann_date=m[1].replace("-", ""),
            doc=m[2],
            source=STATIC + r["adjunctUrl"],
            announcement_ms=r["announcementTime"],
        )
        if re.search("公告|说明|提示|意见|关于|声明|问询|回复", title):
            if REVISED.search(title):
                notices.append(rec)
            continue
        if re.search(
            r"2026年半年度报告(全文)?([（(][^()（）]*(更正|修订|更新|补充|修正)[^()（）]*[）)])?$", title
        ):
            candidates.append(rec)
    if not candidates:
        raise Issue("缺件", f"{code} 未检出2026年半年度报告全文")
    candidates.sort(key=lambda r: (r["ann_date"], bool(REVISED.search(r["title"])), int(r["doc"])))
    last = candidates[-1]
    if any(
        n["ann_date"] > last["ann_date"]
        or (n["ann_date"] == last["ann_date"] and not REVISED.search(last["title"]))
        for n in notices
    ):
        raise Issue("更正待核", f"{code} 更正晚于或同日未匹配修订全文：{notices}")
    return dict(last, versions=candidates, notices=notices)


def save_bytes(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with tmp.open("wb") as fp:
        fp.write(body)
        fp.flush()
        os.fsync(fp.fileno())
    tmp.replace(path)


def index_page(payload, page):
    if "announcements" not in payload or "totalAnnouncement" not in payload:
        raise Issue("索引异常", str(payload)[:200])
    rows = payload["announcements"]
    total = payload["totalAnnouncement"]
    if total == 0 and not rows:
        return [], False
    if not isinstance(total, int) or not rows or page > 6:
        raise Issue("索引异常", "公告分页异常")
    return rows, payload.get("hasMore") or total > page * 30


class Source:
    def __init__(self, directory, seconds, limit):
        self.base = directory
        self.deadline = time.monotonic() + seconds
        self.limit = limit
        self.requests = 0
        self.rate = directory / "rate.json"
        self.state = read(self.rate) if self.rate.exists() else {}
        self.log = directory / "requests.jsonl"

    def request(self, url, target, params=None):
        clock = datetime.now(CN)
        state = self.state
        wait = max(0.0, state.get("next", 0) - clock.timestamp())
        if self.requests >= self.limit or wait > 10 or time.monotonic() + wait + 20 >= self.deadline:
            raise Pause
        time.sleep(wait)
        day = datetime.now(CN).date().isoformat()
        count = state.get("count", 0) if state.get("day") == day else 0
        if count >= 500:
            raise Pause
        start = time.monotonic()
        state.update(day=day, count=count + 1, next=time.time() + 5)
        atomic_json(self.rate, state)  # 中断也消耗请求名额
        self.requests += 1
        rec = dict(at=now(), url=url, params=params, target=str(target))
        try:
            request = Request(url, data=urlencode(params).encode() if params else None)
            try:
                response = urlopen(request, timeout=16)
            except HTTPError as exc:
                response = exc
            with response:
                status = rec["http"] = response.code
                if status in (429, 401, 403):
                    state["next"] = time.time() + 86400
                    atomic_json(self.rate, state)
                    raise Issue("限速" if status == 429 else "无权限", str(status))
                if status != 200:
                    raise Issue("缺件" if status == 404 else "请求失败", str(status))
                buf = bytearray()
                while piece := response.read(65536):
                    buf.extend(piece)
                    if time.monotonic() > min(self.deadline, start + 90) or len(buf) > 64 * 1024**2:
                        raise Issue("容量或超时", str(len(buf)))
            rec.update(size=len(buf), received_at=now())
            if target.suffix == ".pdf":
                if not buf.startswith(b"%PDF-"):
                    raise Issue("非PDF", repr(buf[:100]))
                save_bytes(target, buf)
                atomic_json(target.with_suffix(".seen"), dict(first_seen_at=now(), url=url))
            else:
                try:
                    data = json.loads(buf)
                    index_page(data, params["pageNum"])
                except (json.JSONDecodeError, UnicodeError) as exc:
                    raise Issue("索引异常", repr(buf[:160])) from exc
                atomic_json(target, dict(response=data, request=rec.copy()))
        except (URLError, HTTPException, ConnectionError, TimeoutError) as exc:
            rec["error"] = str(exc)
            raise Issue("网络失败", str(exc)) from exc
        except Issue as exc:
            rec.update(kind=exc.kind, error=str(exc))
            raise
        finally:
            rec["elapsed"] = time.monotonic() - start
            with self.log.open("a") as f:
                print(json.dumps(rec, ensure_ascii=False), file=f)

    def locate(self, batch, until):
        directory = self.base / "index" / until / batch[0]
        orgs = read(self.base / "orgs.json")
        rows = []
        page = 1
        while True:
            path = directory / f"{page}.json"
            if not path.exists():
                self.request(
                    QUERY,
                    path,
                    dict(
                        pageNum=page,
                        pageSize=30,
                        column="szse",
                        tabName="fulltext",
                        stock=";".join(c[:6] + "," + orgs[c[:6]] for c in batch),
                        searchkey="2026年半年度报告",
                        seDate="2026-07-01~" + until,
                        isHLtitle="false",
                    ),
                )
            result, more = index_page(read(path)["response"], page)
            rows.extend(result)
            if not more:
                break
            page += 1
        return rows, str(directory)

    def materialize(self, doc):
        p = self.base / "pdf" / (doc["doc"] + ".pdf")
        if not p.exists():
            self.request(doc["source"], p)
        seen = p.with_suffix(".seen")
        first = read(seen)["first_seen_at"] if seen.exists() else None
        return dict(doc, pdf=str(p), first_seen_at=first)


def convert(doc):
    if doc.get("text"):
        return doc
    p = Path(doc["pdf"])
    target = p.with_suffix(".txt")
    if not target.exists():
        try:
            output = subprocess.run(
                ["pdftotext", "-layout", str(p), "-"], capture_output=True, check=True, timeout=24
            ).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise Issue("解码失败", str(exc) + str(exc.stderr)[-400:]) from exc
        if not output.strip():
            raise Issue("无文本层", str(p))
        save_bytes(target, output)
    return dict(doc, text=str(target))


def record_error(base, code, exc, stage, **context):
    entry = dict(code=code, at=now(), stage=stage, kind=exc.kind, reason=str(exc), **context)
    atomic_json(base / "errors" / code / (entry["at"] + ".json"), entry)
    atomic_json(base / "blocked" / (code + ".json"), entry)


def acquire(base, seconds, limit):
    source = Source(base, seconds, limit)
    queue = read(base / "queue.json")

    def pending(c):
        stop = base / "blocked" / (c + ".json")
        if stop.exists():
            entry = read(stop)
            if datetime.fromisoformat(entry["at"]).date() >= datetime.now(CN).date():
                return False
            if entry["kind"] in ("无文本层", "解码失败"):
                return False
        return not (base / "ready" / (c + ".json")).exists()

    try:
        for i in range(0, len(queue), 10):
            batch = queue[i : i + 10]
            for c in batch:
                if time.monotonic() >= source.deadline:
                    raise Pause
                if not pending(c):
                    continue
                path = base / "selected" / (c + ".json")
                if not path.exists():
                    stamp = base / "search" / batch[0]
                    stop = base / "blocked" / (c + ".json")
                    if not stamp.exists() or (stop.exists() and read(stop)["stage"] == "版本"):
                        atomic_json(stamp, datetime.now(CN).date().isoformat())
                    try:
                        rows, directory = source.locate(batch, read(stamp))
                    except Issue as exc:
                        for k in batch:
                            if pending(k) and not (base / "selected" / (k + ".json")).exists():
                                record_error(base, k, exc, "检索")
                        break
                    for k in batch:
                        if not pending(k) or (base / "selected" / (k + ".json")).exists():
                            continue
                        try:
                            selected = select(k, rows)
                        except Issue as exc:
                            record_error(base, k, exc, "版本", index=directory)
                        else:
                            atomic_json(base / "selected" / (k + ".json"), dict(selected, index=directory))
                    if not path.exists():
                        continue
                doc = read(path)
                try:
                    if "pdf" not in doc:
                        doc = source.materialize(doc)
                        atomic_json(path, doc)
                    atomic_json(base / "ready" / (c + ".json"), convert(doc))
                except Issue as exc:
                    record_error(base, c, exc, "下载或解码", source=doc["source"])
    except Pause:
        pass
    return source.requests
