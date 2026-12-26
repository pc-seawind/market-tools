"""只处理一个协调端交付的中报文本，纯 CPU，无磁盘状态和外部请求。"""

import re
import socket


def identity(text, code):
    front = "\n".join(text.split("\f")[:40])
    header = "".join(text.lstrip().split("\f")[0].split())
    title = re.search("2026年?半年度报告|半年度报告2026|二[〇零]二六年半年度报告", header)
    # 部分北交所封面是图；再取释义中的报告期，且必须确有合并正文。
    period = re.search(r"报告期指2026年0?1月1日至2026年0?6月30日", "".join(front.split()))
    if "半年度报告摘要" in header or not (title or (period and "本半年度报告" in front and "合并资产负债表" in text)):
        return "封面或释义未定位2026年半年报全文"
    ticker = code[:6]
    label = r"(?:(?:公司|股票|证券)\s*代码\s*[:：]?|A\s*股[:：])\s*" + ticker + r"(?!\d)"
    dual = r"(?<!\d)" + ticker + r"\s*[（(]A\s*股[）)]"
    if not (re.search(label, front) or re.search(dual, front)):
        return "未定位对应公司代码"
    return None


def share_cells(text, main):
    # 只采用明确以股为单位的总数；股本元、分红基数、回购、后续变动均不是股数。
    for page, part in enumerate(text.split("\f"), 1):
        lines = part.splitlines()
        for j, line in enumerate(lines):
            if re.match(r"\s*三、股份\s+", line) and j + 2 < len(lines) and "总数" in lines[j + 2]:
                top = re.findall(r"[\d,]+", line)
                bot = re.findall(r"[\d,]+", lines[j + 2])
                if len(top) == len(bot) == 2 and lines[j + 1].count("100.00%") == 2:
                    line = "三、股份总数  " + "  ".join(a + b + "  100%" for a, b in zip(top, bot))

            if re.match(r"\s*三、股份总数\s+", line):
                pair = re.findall(r"(?<![\d,.])(?:\d{1,3}(?:,\d{3})+|\d+)\s+100(?:\.0+)?%?(?=\s|$)", line)
                if len(pair) == 2:
                    return {
                        prefix + "shares": dict(
                            value=int(item.split()[0].replace(",", "")),
                            raw=item.split()[0],
                            unit="股",
                            page=page,
                            table="股份变动表",
                            row="股份总数",
                            column=col,
                            evidence=line if line == lines[j] else "\n".join(lines[j : j + 3]),
                        )
                        for item, col, prefix in zip(pair, ("期初", "期末"), ("opening.", ""))
                    }
            m = re.search(
                r"2026年6月30日[^。；]{0,40}?总股本(?:为)?([\d,]+)(?:\.00)?股", "".join(line.split())
            )
            if m:
                return {
                    "shares": dict(
                        value=int(m[1].replace(",", "")),
                        raw=m[1],
                        unit="股",
                        page=page,
                        table="期末股本说明",
                        row="总股本",
                        column="期末",
                        evidence=line,
                    )
                }
    # 未变动股份：同时要求股本附注“股份总数”两列相等及每股面值依据。
    compact = "".join(text.split())
    if "股份总数及股本结构未发生变化" in compact:
        face = re.search(r"每股面值(?:为)?(?:人民币)?1(?:\.0+)?元", compact)
        if face:
            for page, part in enumerate(text.split("\f"), 1):
                for line in part.splitlines():
                    m = re.fullmatch(r"\s*股份总数\s+([\d,]+)\.00\s+\1\.00\s*", line)
                    if m and main.get("capital", {}).get("value") == int(m[1].replace(",", "")):
                        return {
                            p + "shares": dict(
                                value=int(m[1].replace(",", "")),
                                raw=m[1] + ".00",
                                unit="元",
                                page=page,
                                table="股本",
                                row="股份总数",
                                column=col,
                                evidence=line + "；" + face[0] + "；股份总数及股本结构未发生变化",
                            )
                            for p, col in [("", "期末"), ("opening.", "期初")]
                        }
    return {}


def parse(code, text, statements, notes):
    error = identity(text, code)
    if error:
        return dict(host=socket.gethostname(), error=error)
    main = statements(text)
    extra = notes(text, main["cells"])
    return dict(
        host=socket.gethostname(),
        cells={**main["cells"], **extra["cells"], **share_cells(text, main["cells"])},
        conflicts=main["conflicts"] + extra["conflicts"],
        main_count=len(main["cells"]),
        note_count=len(extra["cells"]),
    )
