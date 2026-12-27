"""Fail-isolated report consumer. No scheduling, publishing or quote acquisition."""
from pathlib import Path
from .action_loop import read,write,now
from .action_report import compose_with_state,publish_weekly,report_sections
from .timing_cli import file_hash


def value_material(out, *, note_at=None, outlook=None, research_at=None):
    """Collect the actual research projection, never request or assign research."""
    from .scope import load
    from .research_observations import render_summary
    from .research_performance import render
    scope = load()
    if scope is None:
        return None
    pool = scope['research_pool']
    from .value_daily import ROOT
    from .value_priority import current
    from .data import HERE
    summary = dict(pool['value_tracking'])
    summary['priority'] = current(HERE / '.cron_state/mt1', scope['epoch'])[1]
    path = ROOT / 'forward' / scope['epoch'] / 'coverage-latest.json'
    if path.exists():
        summary['shadow_coverage'] = read(path)
    from .value_forward import report_windows
    summary['windows'] = report_windows(path.parent, summary['asof'])
    from .value_financial_report import material
    audit = material(ROOT, scope['epoch'], note_at=note_at, outlook=outlook, research_at=research_at)
    text = render_summary(summary)
    if audit is not None:
        summary['financial_audit'] = audit
        text += '\n\n' + audit['text']
        # 独立材料也要有逐股补证；原报告的逐股部分由 company_line 输出，避免重复。
        if 'condition' in audit:
            sections = [audit[k]['items'] for k in ('recheck', 'condition', 'capital', 'outlook')]
            if 'observation' in audit:
                sections.append(audit['observation']['items'])
            for code in dict.fromkeys(c for section in sections for c in section):
                text += '\n\n' + '；'.join(s[code]['text'] for s in sections if code in s)
        elif 'recheck' in audit:
            for code, row in audit['recheck']['items'].items():
                text += '\n\n' + row['text']
                if code in outlook['codes']:
                    text += '；' + outlook['items'][code]['text']
    write(out/'value-tracking.json', summary)
    write(out/'value-tracking.md', text)
    write(out/'research-performance.json', pool['performance'])
    write(out/'research-performance.md', render(pool['performance']))
    return summary


def cycle(phase,root,out,first=None,second=None,company=None,asof=None):
    if phase not in ('morning','evening','weekly'):raise ValueError('unsupported_report_phase')
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    result={'phase':phase,'not_published':True,'collection_role':'separate run/execution-worker',
            'production_schedule_unchanged':True,'started_at':now()}
    tracking = value_material(out)
    if tracking is not None:
        result['value_tracking'] = {'asof': tracking['asof'], 'material': str(out/'value-tracking.json'),
                                    'performance': str(out/'research-performance.json')}
    sections = report_sections(first,second,company,morning=phase=='morning', tracking=tracking) if phase!='weekly' else None
    # Research refresh is bounded and asynchronous; failure cannot block MT13.
    if phase!='weekly' and company:
        from .ta_pipeline import request_refresh
        result['research_refresh']=request_refresh(Path(company).parent,phase)
    try:
        if phase=='weekly':
            result['report']=publish_weekly(root,asof or now(),out/'weekly.json')
        else:
            manifest=read(Path(root)/'latest.json')['manifest']
            result['report'],s=compose_with_state(first,second,company,manifest,out/'daily.md',sections=sections)
            result['technical_asof']=s['asof'];result['quote_dates']=sorted({c['quote_date'] for c in s['cards']})
            result['execution_model']=s.get('execution_model','strict-open-v1')
        result['status']='technical_report_ready'
    except Exception as e:
        result.update(status='technical_failed_base_report_unblocked',error_type=type(e).__name__)
        if phase!='weekly':
            # A technical failure never suppresses the caller's already built
            # three sections. Do not fabricate missing market/research sections.
            text=sections+'\n\n本轮未取得技术信号，以上行情与判断不受影响。\n'
            target=out/'base-report-with-warning.md';write(target,text)
            result['fallback']={'path':str(target),'sha256':file_hash(target)}
        else:
            target=out/'weekly-status.md';write(target,'**技术周报未完成，原周报其他部分不受影响。**\n')
            result['fallback']={'path':str(target),'sha256':file_hash(target)}
    try:
        from .ta_workflow import report_inbox
        result['research_workflow']=report_inbox(out,asof or now())
    except Exception as e:
        result['research_workflow']={'status':'inbox_failed','owner':'investment-agent:existing-daily-and-weekend','reason':type(e).__name__,'base_report_unblocked':True}
    if phase != 'weekly':
        from .huatai_daily import publication_parts
        target = out / 'daily.md' if 'report' in result else out / 'base-report-with-warning.md'
        if phase == 'evening':
            import os
            base = os.environ.get('HUATAI_REPORT_BASE')
            if base:
                from .huatai_view import comparison
                try:
                    review = comparison(base)
                    context = out / 'huatai-comparison.json'
                    write(context, review)
                    result['huatai'] = {'status': 'comparison_ready', 'context': str(context),
                        'coverage': len(review['stocks']), 'success': sum(bool(s['today']) for s in review['stocks'])}
                except (OSError, ValueError, KeyError) as e:
                    result['huatai'] = {'status': 'comparison_failed', 'reason': str(e)}
        result['publication'] = publication_parts(target, out)
    result['finished_at']=now();write(out/'consumer-receipt.json',result)
    return result


def verify_run(root,capture_dir,report_dirs):
    """Read-only natural-run audit; never infer that no signal means failure/success."""
    import hashlib
    from pathlib import Path
    from .action_loop import snapshots,read
    capture=Path(capture_dir);worker=read(capture/'worker-result.json')
    checked=[]
    for meta in sorted((capture/'sources').glob('*.meta.json')):
        m=read(meta);raw=meta.with_name(meta.name.replace('.meta.json','.raw'))
        if hashlib.sha256(raw.read_bytes()).hexdigest()!=m['sha256']:raise ValueError('raw_hash_mismatch:'+str(raw))
        checked.append(str(raw))
    history=snapshots(root)
    if not history:raise ValueError('empty_ledger')
    s=history[-1][1]
    if s.get('execution_model','strict-open-v1')!=worker['execution_model']:raise ValueError('model_mismatch')
    reports=[]
    for directory in report_dirs:
        p=Path(directory)/'consumer-receipt.json'
        receipt=read(p) if p.exists() else None
        files=[]
        for report in sorted(Path(directory).glob('*')):
            if report.is_file() and report.suffix in ('.md','.json'):
                body=report.read_bytes();sha=hashlib.sha256(body).hexdigest()
                if receipt and receipt.get('report',{}).get('out')==str(report):
                    expected=receipt['report'].get('sha256')
                    if expected and sha!=expected:raise ValueError('report_hash_mismatch:'+str(report))
                files.append({'path':str(report),'sha256':sha,'content':body.decode('utf-8')})
        reports.append({'path':str(p),'receipt':receipt,'missing':not p.exists(),'files':files})
    return {'read_only':True,'worker':worker,'verified_raw_count':len(checked),'verified_snapshots':len(history),
            'latest_manifest':history[-1][0],'execution_model':s.get('execution_model'),
            'signals':list(s['ledger'].values()),'positions':s['positions'],'closed':s['closed'],
            'cards':s['cards'],'reports':reports,'validated':False,
            'note':'原响应/归档完整性核验不等于自然信号必出现、可成交或收益有效；核对worker时刻/状态与报告缺失项。'}
