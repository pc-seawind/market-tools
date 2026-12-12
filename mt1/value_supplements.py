"""Append-only, event-specific comparators and dated corporate-action reviews."""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from .data import atomic_json
from .review_time import instant


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS peer_origins(epoch TEXT, event TEXT, payload TEXT, PRIMARY KEY(epoch,event))')
    db.execute('CREATE TABLE IF NOT EXISTS action_reviews(epoch TEXT, code TEXT, checked_at TEXT, payload TEXT, '
               'PRIMARY KEY(epoch,code,checked_at))')


def register(db, epoch, observed, stamp, *, membership=None, clearances=None, reconstructed=False):
    """Never update a previous origin, coverage window or daily close."""
    before = db.total_changes
    if membership:
        members = membership['members']
        groups = defaultdict(list)
        for code, (sector, _) in members.items():
            groups[sector].append(code)
        for leg in observed:
            event = leg['start']
            code = event['code']
            if code not in members:
                continue
            sector, name = members[code]
            visible = membership['visible_at']
            late = instant(visible) > instant(event['recorded_at'])
            payload = dict(code=code, sw=sector, name=name, visible_at=visible,
                           asof=membership['asof'], registered_at=stamp,
                           reconstructed=reconstructed, after_event=late,
                           peers=[c for c in groups[sector] if c != code], sources=membership['sources'])
            db.execute('INSERT INTO peer_origins VALUES (?,?,?) ON CONFLICT DO NOTHING',
                       (epoch, event['request_id'], json.dumps(payload, ensure_ascii=False)))
    peer_count = db.total_changes - before
    codes = {leg['start']['code'] for leg in observed}
    for code, review in (clearances or {}).items():
        if code not in codes:
            continue
        checked = instant(review['checked_at'])
        if checked > instant(stamp) or review['code'] != code:
            raise ValueError('公司行动核查时点或证券不符：' + code)
        payload = dict(review, registered_at=stamp)
        db.execute('INSERT INTO action_reviews VALUES (?,?,?,?) ON CONFLICT DO NOTHING',
                   (epoch, code, checked.isoformat(), json.dumps(payload, ensure_ascii=False)))
    return {'peer_origins': peer_count, 'action_reviews': db.total_changes - before - peer_count}


def read(db, epoch):
    cohorts = {k: json.loads(v) for k, v in db.execute(
        'SELECT event,payload FROM peer_origins WHERE epoch=?', (epoch,))}
    clearances = defaultdict(list)
    for code, raw in db.execute(
            'SELECT code,payload FROM action_reviews WHERE epoch=? ORDER BY checked_at DESC', (epoch,)):
        clearances[code].append(json.loads(raw))
    return cohorts, clearances


def main():
    from .research_pool import snapshot
    from .research_work import scope_epoch
    from .research_observations import ledger, legs
    cmd = argparse.ArgumentParser(description='追加既有成员资料或有来源的公司行动核查，不改研究事件')
    cmd.add_argument('--scope', required=True, type=Path)
    cmd.add_argument('--membership', type=Path)
    cmd.add_argument('--clearances', type=Path)
    cmd.add_argument('--out', required=True, type=Path)
    args = cmd.parse_args()
    if not (args.membership or args.clearances):
        cmd.error('需指定行业成分或公司行动记录')
    epoch = scope_epoch(args.scope.read_bytes())
    stamp = datetime.now(timezone.utc).isoformat()
    observed = legs(snapshot(args.scope, epoch)['events'])
    with closing(sqlite3.connect(ledger(args.scope).resolve().as_uri() + '?mode=rw', uri=True)) as db, db:
        schema(db)
        db.execute('BEGIN IMMEDIATE')
        receipt = register(db, epoch, observed, stamp, reconstructed=True,
                           membership=json.loads(args.membership.read_text()) if args.membership else None,
                           clearances=json.loads(args.clearances.read_text()) if args.clearances else None)
    receipt.update(registered_at=stamp, path=str(ledger(args.scope)), scope_epoch=epoch)
    atomic_json(args.out, receipt)
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
