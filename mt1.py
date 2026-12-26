#!/usr/bin/env python3
"""MT-1.0 single-command data/report and explicit evidence event entry points."""
import argparse
import json
import sys
from datetime import datetime, timezone, date
from pathlib import Path

# Detached jobs use PYTHONSAFEPATH=1: explicitly register this CLI's package
# location instead of relying on Python implicitly trusting the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mt1.data import HERE, atomic_json, cn_calendar, foreign_calendar
from mt1.calendar import gate
from mt1.pipeline import run, migrate
from mt1.store import Store
from mt1.plans import reduce_plan, eligible
from mt1.methods import reduce_method, register_existing
from mt1.backtest import replay
from mt1.finalize import finalize


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',default=str(HERE/'.cron_state/mt1'))
    parser.add_argument('--scope', default=__import__('os').environ.get('MT1_TRACKING_SCOPE', '/home/emox/work/investment/reference/tracking-scope.json'))
    sub=parser.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('run')
    p.add_argument('phase',choices=['morning','evening','saturday','sunday'])
    p.add_argument('--investment-dir',default='/home/emox/work/investment')
    p.add_argument('--fixture'); p.add_argument('--now'); p.add_argument('--run-id')
    p.add_argument('--collect',action='store_true'); p.add_argument('--max-stocks',type=int,default=0)
    for cmd in ('plan-event','method-event'):
        p=sub.add_parser(cmd); p.add_argument('--input',required=True)
    p=sub.add_parser('backtest'); p.add_argument('--input',required=True); p.add_argument('--out',required=True)
    p=sub.add_parser('watchlist'); p.add_argument('--execute',action='store_true')
    p=sub.add_parser('finalize'); p.add_argument('--input',required=True); p.add_argument('--investment-dir',default='/home/emox/work/investment')
    p=sub.add_parser('register-existing-method'); p.add_argument('--reviewer',required=True)
    p=sub.add_parser('verify'); p.add_argument('--asof')
    p=sub.add_parser('value-daily')
    p.add_argument('--with-shadow',action='store_true')
    p.add_argument('--seed',type=Path,help='已有 seed 的 panel 目录的上级路径')
    p=sub.add_parser('value-idle')
    p.add_argument('--asof', required=True)
    p.add_argument('--supplement', action='store_true', help='同价格日原有的一次性追加批（须先闭合 idle）')
    p=sub.add_parser('sweep')
    p.add_argument('--asof',required=True)
    p.add_argument('--batch-size',type=int,default=100)
    p.add_argument('--workers',type=int,default=4)
    p.add_argument('--attempts',type=int,default=2)
    p.add_argument('--calls-per-second',type=float,default=3)
    p.add_argument('--max-seconds',type=int,default=6600)
    p.add_argument('--max-batches',type=int,default=0)
    p=sub.add_parser('coldstart-export'); p.add_argument('--out',required=True); p.add_argument('--batch-size',type=int,default=10)
    p=sub.add_parser('evidence'); p.add_argument('--kind',choices=['dispatch','delivery','inventory','collect-dispatch'],default='inventory'); p.add_argument('--run-id'); p.add_argument('--input')
    p=sub.add_parser('data-backfill');p.add_argument('--input',required=True);p.add_argument('--max-requests',type=int,default=100)
    p=sub.add_parser('data-audit')
    p=sub.add_parser('forward-harvest');p.add_argument('--source',required=True);p.add_argument('--panel');p.add_argument('--out',required=True)
    p=sub.add_parser('parallel-cycle');p.add_argument('phase',choices=['morning','evening','saturday','sunday']);p.add_argument('--panel');p.add_argument('--reviews')
    p=sub.add_parser('parallel-collect'); p.add_argument('--out',required=True)
    p=sub.add_parser('parallel-current'); p.add_argument('--panel',required=True); p.add_argument('--out',required=True); p.add_argument('--reviews')
    p=sub.add_parser('parallel'); p.add_argument('--panel',required=True); p.add_argument('--out',required=True); p.add_argument('--reviews')
    p=sub.add_parser('daily-track'); p.add_argument('--out',required=True); p.add_argument('--run-id'); p.add_argument('--archive-root'); p.add_argument('--execution-id')
    p=sub.add_parser('archive-evidence'); p.add_argument('--input',required=True); p.add_argument('--archive-root')
    p=sub.add_parser('weekly-evidence'); p.add_argument('--out',required=True); p.add_argument('--asof'); p.add_argument('--archive-root'); p.add_argument('--expected',help='expected occurrence and execution evidence JSON')
    p=sub.add_parser('research-replay'); p.add_argument('--source',required=True); p.add_argument('--out',required=True)
    p=sub.add_parser('research-performance'); p.add_argument('--observations'); p.add_argument('--out',required=True)
    p=sub.add_parser('research-event'); p.add_argument('--input',required=True)
    p=sub.add_parser('research-status'); p.add_argument('--out',required=True); p.add_argument('--since')
    p=sub.add_parser('research-task'); p.add_argument('--input',required=True)
    p=sub.add_parser('research-inventory'); p.add_argument('--out',required=True)
    p=sub.add_parser('research-work')
    work=p.add_subparsers(dest='work_cmd',required=True)
    work.add_parser('priority').add_argument('mode',choices=['v1','v2'])
    work.add_parser('register').add_argument('--source',required=True)
    for cmd in ('assign','record','report'):
        w=work.add_parser(cmd); w.add_argument('--run-id',required=True)
        if cmd=='record': w.add_argument('--input',required=True)
        if cmd=='report': w.add_argument('--out',required=True)
    p=sub.add_parser('plans')
    args=parser.parse_args()
    import os
    os.environ['MT1_TRACKING_SCOPE'] = args.scope
    from mt1.scope import load
    if args.cmd=='value-idle':
        from mt1.value_daily import ROOT
        from mt1.value_inventory import idle
        result=idle(ROOT, load(args.scope)['epoch'], date.fromisoformat(args.asof).isoformat(),
                    supplement=args.supplement)
        print(json.dumps(result, ensure_ascii=False))
        return
    if args.cmd=='value-daily':
        from mt1.value_daily import run as value_daily
        result=value_daily(args.state_dir,args.scope)
        if args.with_shadow:
            from mt1.value_daily import ROOT, shadow
            from mt1.value_inventory import launch, launch_notes
            result['shadow']=shadow(result,args.state_dir,args.scope,seed=args.seed)
            if not result['shadow']['provider_errors']:
                from mt1.value_priority import publish_priority
                result['priority']=publish_priority(args.state_dir,result['scan']['scope_epoch'],ROOT,
                                                    completed=result['scan'])
            result['idle_dispatch']=launch(ROOT,result,args.scope)
            result['notes_dispatch']=launch_notes(ROOT,result['scan']['scope_epoch'])
        print(json.dumps(result, ensure_ascii=False))
        if result.get('shadow',{}).get('provider_errors'):
            raise SystemExit(75)
        return
    if args.cmd=='research-work':
        from mt1 import research_work as rw
        if args.work_cmd=='priority':
            from mt1.value_priority import publish_priority
            from mt1.value_daily import ROOT
            value=publish_priority(args.state_dir,load()['epoch'],ROOT,mode=args.mode)
        elif args.work_cmd=='register':
            value=rw.register(args.state_dir,args.source,load())
        elif args.work_cmd=='assign':
            value=rw.assign(args.state_dir,load(),args.run_id)
        elif args.work_cmd=='record':
            value=rw.record(args.state_dir,args.scope,args.run_id,json.loads(Path(args.input).read_text()))
        else:
            value=rw.report(args.state_dir,args.scope,args.run_id)
            atomic_json(args.out,value)
            Path(args.out+'.md').write_text(rw.render(value))
            print('RESULT_JSON='+args.out)
            return
        print(json.dumps(value,ensure_ascii=False))
        return
    if args.cmd not in ('archive-evidence', 'research-status'): load()
    if args.cmd=='research-replay':
        from mt1.research_pool import replay
        print(json.dumps(replay(args.source,args.out,args.scope),ensure_ascii=False)); return
    if args.cmd=='research-performance':
        from mt1.research_performance import evaluate, render, read_bundle
        bundle=json.loads(Path(args.observations).read_text()) if args.observations else read_bundle(args.scope)
        scope=load()
        value=evaluate(scope['research_pool'],bundle)
        dest=Path(args.out); dest.mkdir(parents=True,exist_ok=False)
        import hashlib
        (dest/'sources').mkdir()
        for source in value['sources']:
            raw=Path(source['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=source['sha256']: raise ValueError('performance source changed before freeze')
            (dest/'sources'/source['sha256']).write_bytes(raw)
        (dest/'performance.json').write_text(json.dumps(value,ensure_ascii=False,indent=2))
        (dest/'report.md').write_text(render(value))
        (dest/'scope-input.json').write_bytes(Path(args.scope).read_bytes())
        (dest/'events-input.json').write_text(json.dumps(scope['research_pool']['events'],ensure_ascii=False,indent=2))
        if bundle is not None: (dest/'observations-input.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2))
        receipt={'mode':'readonly_cli_audit_not_scheduler_attestation','scope_epoch':scope['epoch'],
                 'files':{str(p.relative_to(dest)):hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.rglob('*') if p.is_file()}}
        (dest/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
        print('RESULT_JSON='+str(dest/'performance.json')); return
    if args.cmd=='research-task':
        from mt1.research_tasks import apply
        print(json.dumps(apply(args.scope,json.loads(Path(args.input).read_text())),ensure_ascii=False)); return
    if args.cmd=='research-inventory':
        from mt1.research_tasks import inventory, render_inventory
        scope=load(); value=inventory(args.scope, scope['epoch'])
        dest=Path(args.out); dest.mkdir(parents=True,exist_ok=False)
        atomic_json(dest/'inventory.json',value)
        (dest/'report.md').write_text(render_inventory(value))
        print('RESULT_JSON='+str(dest/'inventory.json')); return
    if args.cmd=='research-event':
        from mt1.research_pool import apply
        print(json.dumps(apply(args.scope,json.loads(Path(args.input).read_text())),ensure_ascii=False)); return
    if args.cmd=='research-status':
        from mt1.research_pool import report
        scope=load()
        from mt1.value_priority import current
        scope['research_pool']['value_tracking']['priority']=current(args.state_dir,scope['epoch'])[1]
        if args.since:
            from mt1.research_tasks import snapshot
            scope['research_pool']['tasks']=snapshot(args.scope,scope['epoch'],since=args.since)
        atomic_json(args.out,scope['research_pool'])
        Path(args.out+'.md').write_text(report(scope))
        print('RESULT_JSON='+args.out); return
    if args.cmd in ('archive-evidence','weekly-evidence'):
        from mt1.longitudinal import archive, weekly_index, DEFAULT_ROOT
        root=args.archive_root or DEFAULT_ROOT
        if args.cmd=='archive-evidence':
            bundle=json.loads(Path(args.input).read_text())
            bundle.setdefault('materials',[]).append({'name':'submitted-bundle.json','path':args.input})
            print(json.dumps(archive(root=root,**bundle),ensure_ascii=False))
        else:
            value=weekly_index(root,asof=args.asof,current_epoch=load()['epoch'],expected=json.loads(Path(args.expected).read_text()) if args.expected else None)
            materials=[{'name':'expected-executions.json','path':args.expected}] if args.expected else []
            if Path(args.out).exists(): materials.append({'name':'previous-index.json','path':args.out})
            receipt=archive(root=root,job='weekly-evidence',run_id=value['asof'],trade_date=value['asof'],scope_epoch=load()['epoch'],result=value,materials=materials)
            atomic_json(args.out,{**value,'archive':receipt})
            print('RESULT_JSON='+args.out)
        return
    if args.cmd=='daily-track':
        started_at=datetime.now(timezone.utc).isoformat()
        from mt1.daily_tracking import track
        result=track(args.scope)
        from mt1.research_observations import attach_daily
        attach_daily(args.scope,result,args.out,state=args.state_dir)
        from mt1.longitudinal import archive, DEFAULT_ROOT
        from zoneinfo import ZoneInfo
        day=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
        materials=[{'name':'scope.json','path':args.scope}, {'name':'provider-inputs.json','content':json.dumps(result['inputs'],ensure_ascii=False),'representation':'parsed_provider_rows_not_raw_http'}]
        if Path(args.out).exists(): materials.append({'name':'previous-handoff.json','path':args.out})
        scope=load()
        events=[{'kind':'holding' if row['holding_status']=='confirmed' else 'recommendation' if row.get('research_recorded_state')=='recommended' else 'research',
                 'origin_id':row['code'] if row['holding_status']=='confirmed' else row['research_event_id'],
                 'status':'blocked' if row['status']=='failed' else 'pending',
                 'verification_target':'行情与条件证据持续核验；长期结论留周报',
                 'original_judgment':'用户持仓事实，不是策略BUY' if row['holding_status']=='confirmed' else '正式推荐事件待原文核验' if row.get('research_recorded_state')=='recommended' else '研究观察或退出后验证事件，非交易；原文待独立核验',
                 'reference_price':None,'condition_status':row['condition_status']} for row in result['rows']]
        result['archive']=archive(root=args.archive_root or DEFAULT_ROOT,job='daily-track',run_id=args.run_id or day,trade_date=day,scope_epoch=scope['epoch'],result=result,materials=materials,events=events,execution={'execution_id':args.execution_id or 'daily-track:'+(args.run_id or day),'started_at':started_at,'completed_at':datetime.now(timezone.utc).isoformat(),'status':result['status'],'source':'local_process_clock; not_scheduler_attestation'})
        atomic_json(args.out,result)
        print('RESULT_JSON='+args.out)
        if result['status']!='ok': raise SystemExit(75)
        return
    if args.cmd=='forward-harvest':
        from mt1.forward import run as forward_run,save_new
        r=forward_run(Path(args.state_dir)/'forward',args.source,args.panel)
        save_new(args.out,r);print(json.dumps(r,ensure_ascii=False));return
    if args.cmd=='parallel-cycle':
        from mt1.parallel_cycle import cycle
        print(json.dumps(cycle(args.state_dir,args.phase,args.panel,args.reviews),ensure_ascii=False));return
    if args.cmd=='parallel-collect':
        from mt1.parallel_collect import collect
        collect(args.out); return
    if args.cmd in ('parallel','parallel-current'):
        if args.cmd=='parallel-current':
            from mt1.parallel_collect import collect
            collect(args.panel)
        from mt1.parallel import run_parallel
        print(json.dumps(run_parallel(args.state_dir,args.panel,args.out,args.reviews),ensure_ascii=False)); return
    if args.cmd=='data-backfill':
        from mt1.data_readiness import backfill
        r=backfill(args.state_dir,json.loads(Path(args.input).read_text()),args.max_requests)
        print(json.dumps(r,ensure_ascii=False,indent=2));return
    if args.cmd=='data-audit':
        from mt1.data_readiness import audit
        print(json.dumps(audit(args.state_dir),ensure_ascii=False,indent=2));return
    if args.cmd=='coldstart-export':
        from mt1.coldstart import export
        print(json.dumps(export(args.state_dir,args.out,args.batch_size),ensure_ascii=False,indent=2));return
    if args.cmd=='evidence':
        from mt1.evidence import attach,inventory,collect_dispatch
        r=(inventory(args.state_dir) if args.kind=='inventory' else collect_dispatch(args.state_dir,args.run_id) if args.kind=='collect-dispatch' else attach(args.state_dir,args.run_id,args.kind,args.input))
        print(json.dumps(r,ensure_ascii=False,indent=2));return
    if args.cmd=='sweep':
        from mt1.sweep import sweep
        r=sweep(args.state_dir,args.asof,args.batch_size,args.workers,args.attempts,args.calls_per_second,args.max_seconds,args.max_batches)
        print(json.dumps(r,ensure_ascii=False,indent=2))
        if not r['complete'] or r['unavailable_reasons'].get('provider_error'):raise SystemExit(75)
        return
    if args.cmd=='verify':
        from mt1.verify import verify
        print(json.dumps(verify(args.state_dir,date.fromisoformat(args.asof) if args.asof else None),ensure_ascii=False,indent=2)); return
    if args.cmd=='run':
        result=run(args.phase,args.state_dir,args.investment_dir,
                   datetime.fromisoformat(args.now) if args.now else None,
                   json.loads(Path(args.fixture).read_text()) if args.fixture else None,
                   args.collect,args.max_stocks,args.run_id)
        print(json.dumps({'run_id':result['run_id'],'report_path':result['report_path'],
              'errors':result['errors'],'gates':result['gates']},ensure_ascii=False,indent=2))
        print('RESULT_JSON='+str(Path(args.state_dir)/'runs'/result['run_id']/'report.json'))
        return
    if args.cmd=='finalize':
        print(json.dumps(finalize(json.loads(Path(args.input).read_text()),args.state_dir,args.investment_dir),ensure_ascii=False,indent=2)); return
    if args.cmd=='backtest':
        r=replay(json.loads(Path(args.input).read_text())); atomic_json(args.out,r)
        print(json.dumps(r,ensure_ascii=False,indent=2)); return
    store=Store(Path(args.state_dir)/'plans.db')
    try:
        if args.cmd=='register-existing-method':
            r=register_existing(store,HERE,args.reviewer)
        elif args.cmd in ('plan-event','method-event'):
            d=json.loads(Path(args.input).read_text()); kind='plan' if args.cmd=='plan-event' else 'method'
            reducer=(lambda old, patch: reduce_plan(old, patch, store.latest)) if kind=='plan' else reduce_method
            if d['payload'].get(kind+'_id', d['id']) != d['id']:
                raise ValueError('entity id mismatch')
            current=store.latest('plan:'+d['id']) or {} if kind=='plan' else {}
            proposed={**current,**d['payload']}
            if kind=='plan' and (proposed.get('state')=='BUY' or proposed.get('unheld_direction')=='BUY'):
                now=datetime.now(timezone.utc)
                current=store.latest('plan:'+d['id']) or {}
                market=d['payload'].get('market',current.get('market'))
                cal=cn_calendar(now) if market=='CN' else foreign_calendar(now,market)
                g=gate(cal,market,'morning',now)
                if not g['allowed']: raise ValueError('BUY blocked by market calendar: '+g['reason'])
            r=store.apply(kind+':'+d['id'],d['expected_version'],d['request_id'],d['payload'],d['reason'],reducer)
        elif args.cmd=='watchlist':
            from watchlist_sync import sync_buys
            if args.execute:
                now=datetime.now(timezone.utc)
                if not gate(cn_calendar(now),'CN','morning',now)['allowed']:
                    raise ValueError('watchlist execution blocked by CN calendar')
            buys=[{'code':p['code'],'name':p.get('name',''),'reason':f"MT-1.0 {p['plan_id']} v{p['version']}",
                   '_mt1_final_plan':p} for p in store.all() if p['market']=='CN' and eligible(p,date.today(),store.latest)]
            r=sync_buys(buys,group='默认组',cooldown_days=30,dry_run=not args.execute,source='MT-1.0-final', method_lookup=store.latest)
        else: r=store.all()
        print(json.dumps(r,ensure_ascii=False,indent=2))
    finally: store.close()


if __name__=='__main__': main()
