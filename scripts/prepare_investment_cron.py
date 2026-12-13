"""Prepare the 16-job investment cutover; no live mutations."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from investment_cron import HERE, ROOT, SCOPE, SLOTS, TZ


PLAN = SCOPE.parent / "operations/investment-cron/expected-executions.json"
CLI = f"/usr/bin/python3 {HERE}/investment_cron.py"
MT = f"/usr/bin/python3 {HERE}/mt1_job.py"
REPORTS = {
    "morning-market-brief": "morning",
    "evening-market-recap": "evening",
    "weekend-saturday-recap": "saturday",
    "weekend-sunday-preview": "sunday",
    "weekend-sunday-closeout": "closeout",
}
BLOCKS = ("EXPECTED_REVISION_3", "R3_EXPECTED_EXECUTIONS", "DURABLE_ARCHIVE_CLI_V1",
          "LONGITUDINAL_EVIDENCE_V1", "TRACKING_SCOPE_RESET_V1", "WEEKEND_LOOP_V1",
          "RESEARCH_POOL_LIFECYCLE_V1", "RESEARCH_WORK_V1", "RESEARCH_VALUE_V2", "REPORT_BRIEF_V1")
RESEARCH_WORK = {"evening-market-recap", "weekend-sunday-closeout"}
BASE = f"""在既有 home-ubuntu 路由运行。持仓、候选与推荐以当前 {SCOPE} 为准，不写回 scope，不把持仓外研究当正式准入。沿用当前任务的实盘/自选禁写边界。
只记录本轮真实日期、来源及产物，缺失写明；不重跑成功产物，不查历史部署目录、--help、SHA/mtime 或重复校验已登记输入。"""
EVIDENCE = f"""留档：记录本轮实际结果、失败和输入，不将计划时间写为实测；执行 ID 为 cron:<cron 名>:YYYYMMDDTHHMM（北京时间计划分钟），run_id 为 <cron 名>-YYYYMMDDTHHMM。用 {MT} archive-evidence --input <本轮bundle> 写一次回执；已有脚本归档的直接用回执，不重复归档或重算 hash。"""
WEEKLY = f"""本轮周度执行核验只用预登记 {PLAN}；运行 {MT} --scope {SCOPE} weekly-evidence --asof <当前带时区的时间> --expected {PLAN} --out <唯一结果>。这是切换后前瞻清单，其前历史用既有独立归档，保留缺口、不得回填执行；未登记或超出清单覆盖窗口明确未核验。"""
RESEARCH = """研究状态：读本轮 research-status 和已分配任务，旧任务优先、不自行补足名额。发现≠开研≠入池≠正式计划；真正完成才记 research-event，正式计划走 finalize。写入任务状态时才按 market-tools/docs/research-task-disposition.md 的状态契约处理。最终正文展示任务出入账和逾期；周六区分持仓、持仓外原判断核验、退出后表现；周日区分持仓、持仓外机会、池变更。展示原技术信号，不因置信度降级；无成本不算实盘盈亏。"""
ROUTE = """先完成正式正文再工程注记；沿用已登记飞书群与文档入口、留实际发送回执，不伪造链接。"""


def strip_blocks(prompt, blocks=BLOCKS):
    for block in blocks:
        prompt = re.sub(r"^\[" + block + r"\]\n.*?^\[/" + block + r"\]\s*",
                        "", prompt, flags=re.M | re.S)
    return prompt.strip()


def wire_research(name, prompt):
    if name not in REPORTS:
        return prompt
    body = strip_blocks(prompt, ("RESEARCH_WORK_V1", "RESEARCH_VALUE_V2"))
    status_cli = f"/usr/bin/python3 {HERE}/mt1.py research-status"
    value = f"""[RESEARCH_VALUE_V2]
荐股按中长期价值：看个股对自身历史与可比同行的估值（市盈率不适用时说明替代口径）、盈利与现金流成长、细分竞争地位及逻辑失效条件，优先研究有低估依据的公司。不因当日涨跌、量价、技术信号、板块热度或短期催化决定推荐。技术卡原样分栏，与价值推荐、真实持仓互不替代。
每只新推荐都先说明：哪块业务支撑盈利，现价可能低估了哪项可持续盈利或现金流、或高估了哪项风险，哪些具体证据支撑这种差异，以及什么会推翻判断。用可比口径或明示假设把经营与现价连起来；低 PE、略低于历史中位数、板块均值或单季增速都不能单独作理由。把这个理由放在正文首段，不只发指标。
现有证据有具体的低估逻辑，就可给价值研究推荐；逐条写清缺什么、为什么重要、什么信源能补。不因缺项或未完成正式交易签审自动降级或拒绝；不能编造数据，也不为凑数给无依据的推荐。
用 `{status_cli} --out <本轮目录/research-status.json>` 的 recommendation_watchlist 作为推荐关注列表：推荐入账即进入；列新增、结论变化和待复核，价值逻辑及缺口优先，短期行情只作独立记录。研究推荐不触发模拟或真实交易，不改真实持仓和外部自选；正式计划另走 finalize。本段覆盖旧文中与之冲突的推荐期限、技术门槛、签审及列表口径。
[/RESEARCH_VALUE_V2]"""
    if name not in RESEARCH_WORK:
        return value + "\n\n" + body
    work_cli = f"/usr/bin/python3 {HERE}/mt1.py research-work"
    publish = (
        "将结果 Markdown 原样纳入晚报第三部分，主群摘要提炼新结论，不另发重复日报。"
        if name == "evening-market-recap" else
        "将结果 Markdown 纳入本轮收口正文。有新增观察/研究推荐或有依据的淘汰、退出时，"
        "沿用原群只发本轮结论短报，不另发完整周报；分配后全未执行时按异常短报，"
        "无新变化正常静默。"
    )
    return value + "\n\n" + f"""[RESEARCH_WORK_V1]
开场即运行 `{work_cli} assign --run-id <本 cron 的实际 run_id>`。最多两只，先旧任务再新发现；按分配的 priority 与 selection 写明实际批次、切换时间、可评分母、命中理由和风险。新研究 V2 四路全量轮取，耗尽才标 V1 补位；待交接或明确回退按实报，未覆盖不算未命中，数据日按原样，不读短线排序，不等 MT11 收益核验或重算扫描。
在固定的 research_deadline_at 前优先完成能给出价值判断的一只。用已存原文和定向补证，写估值、成长、细分领先性、风险、缺项和跨财报验证节点，近期复核不等于投资期限。按 {HERE}/docs/research-work-handoff.md 用 `{work_cli} record --run-id <同一 run_id> --input <单股结果 JSON>` 入账。价值理由成立用 recommended（mispricing_case 写清为什么现价低估及支撑证据，不能只重复估值倍数；列 missing_information，不需要交易签审）；相反证据充分才记不合格/退出；不能形成判断才记待补研究、下一步与检查时点。续接复用实录，不重复研究；机器排序本身不是推荐。
发布前运行 `{work_cli} report --run-id <同一 run_id> --out <本轮目录/research-outcomes.json>`，如实写已记录结论、受阻和未执行；推荐落盘后读本轮 research-status 更新关注列表，不用“无合格股”掩盖故障。{publish} 留存分配、结论 JSON/Markdown 和投递回执。
[/RESEARCH_WORK_V1]

""" + body


def wire_brief(name, prompt):
    if name not in REPORTS:
        return prompt
    body = strip_blocks(prompt, ("REPORT_BRIEF_V1",))
    body = body.replace("技术卡原样分栏", "重大技术信号用自然语言另列")
    body = body.replace("展示原技术信号，不因置信度降级；", "")
    body = body.replace("最终正文展示任务出入账和逾期；", "任务出入账和逾期留档；")
    body = body.replace("将结果 Markdown 原样纳入晚报第三部分", "晚报第三部分只取新结论、实质变化和影响判断的缺口，原文留档")
    base = ("正文与群摘要不贴技术/TA JSON、WAIT 等内部状态、原始规则参数、hash、回执或逐股诊断表。"
            "已登记结果原样留档。重大且有用的信号只用自然中文说对象、发生了什么、影响；没有就省略。"
            "不把缺数据写成无风险，不把技术模拟写成实盘。此段优先于旧合同的全文附录、信号原样呈现及逐股展开要求。")
    phase = REPORTS[name]
    phase_rule = ""
    if phase == "morning":
        body = body.replace("三表和产物结构", "产物结构")
        body = body.replace(
            "必须先交付原三部分：三地指数和关注股行情、趋势预测与外部观点对照、公司研究与逐只走势跟踪；工程状态只能末尾注记。",
            "按本段的三类早报正文交付，不追加个股详解和工程状态。"
        ).replace("真实first.md/second.md/company.md", "真实first.md/second.md/company.json")
        phase_rule = (
            "\n早报三段：first.md 只写昨晚至早盘新增外盘要点；second.md 写今早大盘方向和重大信号；"
            "第三个输入是 company.json（每股一个对象：code、name、direction、basis；JSON 数组，覆盖现行跟踪股），"
            "由发布器生成一张表（名称/代码｜方向｜一句依据，每股一行），不要再写 company.md 或附加个股详解。"
            "仅确有直接影响某只股的重大新信号才在重大信号处展开一次；不逐只写长预测、技术卡或华泰全文。"
            "方向没有依据就据实写待判断，不用指数观点代填个股；预判输入失败时不把 JSON 原样当正文。")
    elif phase == "evening":
        consumer = HERE / 'docs/mt13/deployment/report-consumers.sh'
        phase_rule = (
            "\n晚报华泰：在正常消费者生成后，读其 huatai-comparison.json 指向的本轮与上一份晚间原文。"
            "逐股比较短中期主要方向、核心驱动和风险条件；仅字句改写或常规行情变化不是结论改变。"
            "一致只写一两句原因加“维持该日晚间判断”；有变才解释变了什么及原因，不重贴原文。"
            "没有有效前日判断或本轮失败不能写维持。按现行 REPORT-CONTRACT 生成逐股结论 JSON，再运行 "
            f"bash {consumer} evening-view <消费者目录> <结论JSON> <唯一发布包目录>。"
            "用该发布包 publication-parts.json 发布；如未能完成比较，发简短缺口，不以全文填补，不重发华泰请求。")
    return f"[REPORT_BRIEF_V1]\n{base}{phase_rule}\n[/REPORT_BRIEF_V1]\n\n{body}"


def compact(name, old):
    if name in SLOTS:
        return ("改由 home-ubuntu 的 investment-cron systemd timer 在原时点执行。"
                "本 Gateway 记录仅用于配置回退，不得手动触发重复生产。")
    body = strip_blocks(old)
    body = re.sub(r"(?:本轮|当前|真实|已确认)?9只(?=持仓|ACTIVE|均有档案|原文|确认持仓|的成本|已确认)",
                  "当前范围内", body)
    body = body.replace("周六 7:30 自动触发，在 weekend-saturday-recap 06:00 之后",
                        "周六 07:30 自动触发，消费已完成的日级验证")
    body = body.replace("每周日 10:30", "每周日 04:30")
    body = body.replace("读取 17:00 prefilter 候选 + 搜索源", "消费当日已登记的预筛候选并核验原文")
    if name == "narrative-radar-daily":
        body = re.sub(
            r"(?m)^1\. 读取今日 prefilter handoff：.*$",
            f"1. 读 {ROOT}/narrative-prefilter-daily/registered/<北京时间当日 YYYY-MM-DD>.json；"
            "直接使用 handoff 指向的候选文件。htsc_seed 只读线索；须找到原文才能入库。"
            "未登记或三源失败则如实报缺，不读取前一日代替；正常 0 候选不是失败。",
            body)
    if name in REPORTS:
        phase = REPORTS[name]
        policy = SCOPE.parent / "operations/weekend-loop-policy.md"
        prefix = f"phase={phase}。按 {policy} 只取本阶段的正文、三表和产物结构；其中旧 scope 数量、旧 expected 路径、扫描/验 hash 步骤已由当前规则取代。"
        if phase == "evening":
            body = (f"先运行 `{CLI} evening` 取得当日已登记持仓/推荐行情和 thesis 研判。相同市场、交易日、口径的行直接用于正文，"
                    "只对缺失、实际过晚、不同口径或本阶段需更新的数据做定向补采，保留缺失；预筛、后台核验与研判均不重跑。\n" + body)
        if phase == "closeout":
            body = body.replace("完整检查scope与技术卡覆盖、日期和模型，核对日评timer/journal/最新manifest；",
                                "直接读取已登记的技术卡和后台产物，标明真实覆盖缺口；")
        if phase in ("evening", "morning"):
            prefix += (" 正式报告保留三部分与 MT13 原消费者；沿用 MT13 REPORT-CONTRACT 的现行简报契约，"
                       "不重复核验已登记配置。")
        parts = [BASE, prefix, body, RESEARCH]
        if phase in ("saturday", "closeout"):
            parts.append(WEEKLY)
        parts.extend([EVIDENCE, ROUTE])
        return wire_brief(name, wire_research(name, "\n\n".join(parts)))
    if name == "thesis-enrich-daily":
        body = re.sub(r"(?m)^2\. 检查 .*$",
                      "2. 使用下面已登记的入口，仅 --dry-run，不写回真实 thesis。", body)
        body += f"\n\n脚本传本轮 --run-id / --execution-id，归档 job=thesis-enrich。本轮 summary JSON 带 trade_date、scope_epoch、status、rows；完成归档后调用 `{CLI} register-thesis <本轮summary绝对路径>`，晚报直接消费，不覆盖原稿。"
    if name == "thesis-weekly-review":
        body = re.sub(r"^【周报索引真实入口】.*\n+", "", body)
        body = re.sub(r"(?s)   先运行 summary 模式:.*?   根据输出决定推送方式:",
                      "   直接用首次运行末尾的异动摘要决定推送方式，不二次运行脚本：", body)
    if name == "thesis-weekly-bootstrap":
        body = body.replace("当前范围内均有档案", "当前范围内所有标的均有档案")
    parts = [BASE, body, EVIDENCE]
    return "\n\n".join(parts)


def prepare(jobs, start, epoch, days=90):
    until = start + timedelta(days=days)
    expected, changes = [], []
    for job in sorted(jobs, key=lambda j: j["name"]):
        name = job["name"]
        if name in SLOTS and job["cron"] != SLOTS[name][1]:
            raise ValueError("timer/cron slot mismatch: " + name)
        mi, hr, dom, month, dow = job["cron"].split()
        if dom != "*" or month != "*" or dow not in ("*", "1-5", "0", "1", "6"):
            raise ValueError("unsupported investment schedule: " + job["cron"])
        current = start.replace(hour=int(hr), minute=int(mi), second=0, microsecond=0)
        while current < until:
            weekday = (current.weekday() + 1) % 7
            if current >= start and (dow == "*" or dow == "1-5" and 1 <= weekday <= 5 or dow == str(weekday)):
                stamp = current.strftime("%Y%m%dT%H%M")
                executor = "home-ubuntu systemd timer" if name in SLOTS else "Gateway cron"
                expected.append(dict(execution_id=f"cron:{name}:{stamp}",
                    job={"daily-rec-verify": "daily-track", "thesis-enrich-daily": "thesis-enrich"}.get(name, name),
                    run_id=f"{name}-{stamp}", scope_epoch=epoch, market=None,
                    trade_date=current.date().isoformat(), scheduled_at=current.isoformat(),
                    deadline_at=(current + timedelta(hours=2)).isoformat(),
                    calendar=dict(mode="always", source=f"{executor} {name}: {job['cron']}; 不是开市断言",
                                  verified_at=start.isoformat())))
            current += timedelta(days=1)
        changes.append({"name": name, "before": job, "after": {
            **job, "prompt": compact(name, job["prompt"]), "enabled": name not in SLOTS}})
    expected.sort(key=lambda j: (j["scheduled_at"], j["job"]))
    plan = dict(generated_at=start.isoformat(), valid_from=start.isoformat(),
                valid_until=until.isoformat(), scope_epoch=epoch, expected=expected, executions=[],
                history_policy="切换前的记录和缺口保留在原归档；此清单不回溯填补。")
    return {"plan": plan, "changes": changes}


def units(delivery):
    if not re.fullmatch(r"feishu:oc_[a-zA-Z0-9]+", delivery):
        raise ValueError("not a main Feishu group: " + delivery)
    chat = delivery.split(":")[1]
    yield "investment-cron@.service", (
        "[Unit]\nDescription=Investment deterministic producer %i\n"
        f"[Service]\nType=exec\nWorkingDirectory={HERE}\n"
        f"ExecStart={CLI} run %i --chat {chat}\nRuntimeMaxSec=620\n"
        "Environment=TZ=Asia/Shanghai\n"
    )
    for job, (_, _, calendar) in SLOTS.items():
        yield f"investment-cron-{job}.timer", (
            f"[Unit]\nDescription=Investment schedule: {job}\n"
            f"[Timer]\nOnCalendar={calendar} Asia/Shanghai\n"
            "AccuracySec=1s\nPersistent=false\n"
            f"Unit=investment-cron@{job}.service\n"
            "[Install]\nWantedBy=timers.target\n"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--start", type=datetime.fromisoformat, required=True)
    a = parser.parse_args()
    if a.start.tzinfo is None or a.start.utcoffset() != datetime.now(TZ).utcoffset():
        parser.error("--start requires Beijing time")
    jobs = json.loads(a.snapshot.read_text())
    if len(jobs) != 16 or set(SLOTS) - {j["name"] for j in jobs} or not all(
            j["enabled"] and not j["one_shot"] and j["domain"] == "investment" for j in jobs):
        parser.error("expected exactly 16 enabled investment jobs")
    delivery, = {j["delivery"] for j in jobs if j["name"] in SLOTS}
    a.out.mkdir(parents=True, exist_ok=False)
    changes = prepare(jobs, a.start.astimezone(TZ), json.loads(SCOPE.read_text())["scope_epoch"])
    (a.out / "cutover.json").write_text(json.dumps(changes, ensure_ascii=False, indent=2) + "\n")
    for name, body in units(delivery):
        (a.out / name).write_text(body)


if __name__ == "__main__":
    main()
