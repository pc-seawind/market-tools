"""只抽新增核查的定位行，不重算原财务报表或模型。"""

import re

TOPICS = {
    "重组": "重大资产重组|重组上市|反向购买|同一控制下企业合并|收购.*股权|发行股份购买|置入资产",
    "融资": "长期应付款|融资租赁|应付债券|长期借款|短期借款|一年内到期的非流动负债",
    "现金限制": "不能随时|不属于现金|不属于.*等价物|受限.*资金|保证金|受限资产",
    "应付分类": "应付工程|应付设备|工程设备|应付货款|应付材料|工程款|设备款|应付账款列示",
    "折摊租赁": "使用权资产折旧|使用权资产.*折旧|使用权资产情况|使用权资产原值|租赁负债|固定资产折旧",
    "股本变更": "限制性股票|公司.*总股本|新增股本|实收股本|股份总数|总股本.*股|注册资本.*元|股份变动",
    "摊薄": "稀释每股收益|可转换公司债券|股票期权|可转债转股|稀释性潜在普通股",
    "实付": "已经?支付|已经?收到|注销完成|已完成.*注销|回购.*金额|派发现金|累计支付|回购.*成交|完成登记|募集资金净额|验资报告|置换.*自筹|累计回购|累计已回购|回购.*合计|已归还|归还.*专户",
}


def locate(text):
    hits = {k: [] for k in TOPICS}
    patterns = [(k, re.compile(v)) for k, v in TOPICS.items()]
    for n, page in enumerate(text.split("\f"), 1):
        lines = page.splitlines()
        for i, line in enumerate(lines):
            compact = "".join(line.split())
            if not compact:
                continue
            for topic, rx in patterns:
                if rx.search(compact):
                    hits[topic].append(
                        [
                            n,
                            i + 1,
                            line.strip(),
                            lines[i + 1].strip() if i + 1 < len(lines) else "",
                        ]
                    )
    return hits


def calculate(job, flow, perpetuity):
    return dict(
        code=job["code"],
        matches={doc: locate(text) for doc, text in job["texts"].items()},
    )
