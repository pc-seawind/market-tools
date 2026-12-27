"""复用既有 CPU 槽，按单件压缩回传，避免远端大 JSON 截断。"""

import base64
import json
import zlib

if __package__:
    from .value_v213_model import calculate as pricing
else:
    pricing = calculate  # noqa: F821 同一分片上一层


def calculate(job, flow, perpetuity):
    obj = pricing(job, flow, perpetuity)
    payload = zlib.compress(
        json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
    )
    return dict(code=job["code"], payload=base64.b64encode(payload).decode())
