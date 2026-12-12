"""Tushare report_rc 增量档案。报告日期、供应商更新时间、本地首次可见三者分开。"""

from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
import json
import sqlite3
from zoneinfo import ZoneInfo

from .candidates import number

BJ = ZoneInfo('Asia/Shanghai')
FIELDS = 'ts_code,report_date,report_title,report_type,org_name,author_name,quarter,op_rt,np,eps,create_time'
# 账户试用 10 次/日；本任务独占不超过 6 次，含失败请求和分页。
BUDGET = 6


def update(root, asof, raw, now):
    """调用方持有采集锁；成功日/分页断点独立于公司研究名单。"""
    today = now.astimezone(BJ)
    # 当日下午尚无当日首批；09:15 前也不把昨天当成完整日。
    through = min(
        date.fromisoformat(asof),
        today.date() - timedelta(days=1 if (today.hour, today.minute) >= (9, 15) else 2),
    )
    with closing(sqlite3.connect(root / 'forecasts.db')) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS attempts(day TEXT, report_date TEXT, offset INTEGER);
            CREATE TABLE IF NOT EXISTS pages(day TEXT, offset INTEGER, count INTEGER,
              source TEXT, done INTEGER, PRIMARY KEY(day,offset));
            CREATE TABLE IF NOT EXISTS reports(code TEXT, org TEXT, fiscal_year INTEGER,
              report_date TEXT, first_seen_at TEXT, source TEXT, data TEXT,
              PRIMARY KEY(code,data));
        """)
        # 12/10 研报实际有 12/12 晚才出现的数据，按日增量时保留两个晚到日。
        # 旧版本保留真实首见，分页中断时仍接原窗口和 offset。
        last = db.execute(
            'SELECT day,offset,count,done FROM pages ORDER BY day DESC,offset DESC LIMIT 1'
        ).fetchone()
        (completed,) = db.execute('SELECT max(day) FROM pages WHERE done=1').fetchone()
        day, offset = through, 0
        if last and not last[3]:
            day = date.fromisoformat(last[0])
            offset = last[1] + last[2]
        while day <= through and (not completed or completed < day.isoformat()):
            start = (
                date.fromisoformat(completed) - timedelta(days=1) if completed else day - timedelta(days=2)
            )
            page = root / 'raw' / 'report_rc' / f'{day}-{offset}.json'
            if not page.exists():
                (used,) = db.execute(
                    'SELECT count(*) FROM attempts WHERE day=?', (today.date().isoformat(),)
                ).fetchone()
                if used >= BUDGET:
                    return f'report_rc 本日限量，待续 {day} offset={offset}'
                with db:
                    db.execute(
                        'INSERT INTO attempts VALUES (?,?,?)',
                        (today.date().isoformat(), day.isoformat(), offset),
                    )
            body = raw(
                page,
                'report_rc',
                start_date=start.strftime('%Y%m%d'),
                end_date=day.strftime('%Y%m%d'),
                offset=offset,
                limit=3000,
                fields=FIELDS,
            )
            rows = body['rows']
            done = not body['has_more'] and len(rows) < 3000
            if not rows and not done:
                raise RuntimeError('report_rc 返回空的未完分页')
            with db:
                for x in rows:
                    if not (x['quarter'] and x['quarter'].endswith('Q4') and x['org_name']):
                        continue
                    data = json.dumps(x, ensure_ascii=False, sort_keys=True)
                    db.execute(
                        """INSERT INTO reports VALUES (?,?,?,?,?,?,?)
                                  ON CONFLICT(code,data) DO NOTHING""",
                        (
                            x['ts_code'],
                            ''.join(x['org_name'].split()),
                            int(x['quarter'][:4]),
                            x['report_date'],
                            body['fetched_at'],
                            str(page),
                            data,
                        ),
                    )
                db.execute(
                    'INSERT INTO pages VALUES (?,?,?,?,?)',
                    (day.isoformat(), offset, len(rows), str(page), int(done)),
                )
            if done:
                completed = day.isoformat()
                day, offset = through, 0
            else:
                offset += len(rows)
    return None


def estimates(db, code, asof, frozen_at):
    """首见时钟上的同机构、同预测期比较。迟到报告不回填旧截面。"""
    versions = defaultdict(list)
    year = int(asof[:4])
    for org, fiscal, seen, source, blob in db.execute(
        """SELECT org,fiscal_year,first_seen_at,source,data FROM reports
               WHERE code=? AND fiscal_year BETWEEN ? AND ? AND report_date<=?
               ORDER BY report_date DESC, first_seen_at DESC""",
        (code, year, year + 2, asof.replace('-', '')),
    ):
        if datetime.fromisoformat(seen) > frozen_at:
            continue
        x = json.loads(blob)
        profit = number(x['np'])
        versions[org, fiscal].append(
            dict(
                org_name=org,
                fiscal_year=fiscal,
                fy=fiscal - year + 1,
                nprofit=None if profit is None else profit * 10000,
                eps=number(x['eps']),
                report_date=x['report_date'],
                report_title=x['report_title'],
                first_seen_at=seen,
                create_time=x['create_time'],
                source=source,
            )
        )
    estimates = []
    for reports in versions.values():
        # 同日同机构多个作者只计一次。按供应商更新时间选最新报告；同刻冲突不任取一个。
        def latest(cutoff):
            visible = [r for r in reports if datetime.fromisoformat(r['first_seen_at']) <= cutoff]
            if not visible:
                return None

            def version(r):
                return r['report_date'], r['create_time'] or '', r['first_seen_at']

            newest = max(visible, key=version)
            conflicts = any(
                (r['nprofit'], r['eps']) != (newest['nprofit'], newest['eps'])
                for r in visible
                if version(r) == version(newest)
            )
            if conflicts:
                return dict(newest, nprofit=None, eps=None, conflict=True)
            return newest

        row = latest(frozen_at)
        for days in (30, 90):
            old = latest(frozen_at - timedelta(days=days))
            before = old and old['nprofit']
            after = row['nprofit']
            row[f'base_{days}d'] = old and {
                k: old[k] for k in ('nprofit', 'report_date', 'first_seen_at', 'source')
            }
            row[f'change_{days}d'] = (after - before) / abs(before) if before and after is not None else None
        estimates.append(row)
    return estimates
