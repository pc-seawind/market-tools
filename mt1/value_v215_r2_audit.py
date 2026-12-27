"""仅恢复 1225117554；原请求的单次容量、共享限速、冷却和暂停规则不变。"""

import json
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from http.client import HTTPException
from .data import atomic_json
from .research_work import read, lock
from .value_note_source import now, Issue, Pause, Source, save_bytes, convert

DOC = "1225117554"
PART = 32 * 1024**2


def chunk(src, entry, out, offset):
    start = time.monotonic()
    state = src.state
    count = state["count"] if state["day"] == now()[:10] else 0
    wait = max(0, state["next"] - time.time())
    if (
        count >= 450
        or wait > 10
        or start + wait + 20 >= src.deadline
        or src.requests >= src.limit
    ):
        raise Pause
    time.sleep(wait)
    state.update(day=now()[:10], count=count + 1, next=time.time() + 5)
    atomic_json(src.rate, state)
    src.requests += 1
    span = "bytes=0-" + str(PART - 1) if not offset else f"bytes={PART}-"
    rec = dict(at=now(), url=entry["source"], range=span, ordinal=count + 1)
    try:
        req = Request(entry["source"], headers={"Range": span})
        try:
            resp = urlopen(req, timeout=16)
        except HTTPError as exc:
            resp = exc
        with resp:
            rec["http"] = resp.code
            if resp.code in (429, 401, 403):
                state["next"] = time.time() + 86400
                atomic_json(src.rate, state)
                raise Issue("限速或无权限", str(resp.code))
            if resp.code != 206:
                raise Issue("未按分段返回", str(resp.code))
            header = rec["content_range"] = resp.headers.get("Content-Range", "")
            m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", header)
            if not m:
                raise Issue("响应缺字节范围", header)
            lo, hi, total = map(int, m.groups())
            # 索引 65678 KiB，向上留 1 KiB 舍入余量，单段绝不超过原 64 MiB。
            if (
                lo != offset
                or total <= PART
                or hi != (total - 1 if offset else PART - 1)
                or total > 65679 * 1024
                or hi - lo + 1 > 64 * 1024**2
            ):
                raise Issue("响应越界", header)
            buf = bytearray()
            while piece := resp.read(65536):
                buf.extend(piece)
                if len(buf) > hi - lo + 1 or time.monotonic() > min(
                    src.deadline, start + 90
                ):
                    raise Issue("容量或超时", str(len(buf)))
            if len(buf) != hi - lo + 1:
                raise Issue("响应截断", str(len(buf)))
            if not offset and not buf.startswith(b"%PDF-"):
                raise Issue("非PDF", repr(buf[:100]))
            save_bytes(out, buf)
            rec.update(received_at=now(), size=len(buf))
    except (URLError, HTTPException, ConnectionError, TimeoutError, Issue) as e:
        rec.update(error=str(e), kind=e.kind if isinstance(e, Issue) else "网络失败")
        raise
    finally:
        rec["elapsed"] = time.monotonic() - start
        with src.log.open("a") as fp:
            print(json.dumps(rec, ensure_ascii=False), file=fp)


def restore(root, intake):
    m = read(intake / "intake.json")
    gate = Path(m["gate"])
    raw = Path(m["prior_r1"]) / "raw"
    entry = read(raw / "000419.SZ-2026-01-01~2026-09-30.json")[DOC]
    dest = root / "audit"
    dest.mkdir(exist_ok=True)
    prior = json.loads((intake / "q3/requests.jsonl").read_text().splitlines()[143])
    annual = read(raw / "documents/1225117552.json")
    paths = [
        Path(d) / (DOC + ".pdf") for d in read(intake / "plan-q3.json")["archives"]
    ] + [intake / "q3/pdf" / (DOC + ".pdf")]
    final = dest / "receipt.json"
    with lock(gate / "writer", blocking=False):
        if final.exists():
            return read(final)
        src = Source(gate, 180, 2)
        src.log = dest / "requests.jsonl"
        receipt = dict(
            failure=prior,
            local=[str(p) for p in paths],
            annual=annual,
            before=src.state.copy(),
            start=now(),
        )
        target = next((p for p in paths if p.exists()), dest / (DOC + ".pdf"))
        try:
            if not target.exists():
                files = [dest / "head.bin", dest / "tail.bin"]
                for f, offset in zip(files, (0, PART)):
                    if not f.exists():
                        chunk(src, entry, f, offset)
                save_bytes(target, files[0].read_bytes() + files[1].read_bytes())
                atomic_json(
                    target.with_suffix(".seen"),
                    dict(first_seen_at=now(), url=entry["source"]),
                )
            ref = dict(
                entry,
                pdf=str(target),
                first_seen_at=read(target.with_suffix(".seen"))["first_seen_at"],
            )
            receipt["doc"] = ref
            try:
                receipt["doc"] = convert(ref)
                receipt["status"] = "正文"
            except Issue as e:
                if e.kind != "无文本层":
                    raise
                receipt["status"] = "扫描原件"
        except Pause:
            receipt["status"] = "额度或冷却暂停"
            raise
        except (Issue, URLError, HTTPException, ConnectionError, TimeoutError) as e:
            receipt.update(status="取件或解码失败", error=str(e))
            raise
        finally:
            receipt.update(after=src.state, requests=src.requests, end=now())
            atomic_json(dest / "runs" / (receipt["start"] + ".json"), receipt)
        atomic_json(final, receipt)
        return receipt


if __name__ == "__main__":
    import sys

    print(restore(*map(Path, sys.argv[1:]))["status"])
