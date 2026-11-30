"""Synthetic sources only; no provider, model, publication or production state."""
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mt1 import research_work as rw
from mt1.scope import load
from scripts.prepare_investment_cron import RESEARCH_WORK, wire_research


class ResearchWork(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / 'state'
        self.scope = self.root / 'scope.json'
        self.now = datetime.now(timezone.utc)
        self.data = {'scope_epoch': 'epoch', 'reset_at': self.at(-3), 'active_candidates': [],
                     'confirmed_holdings': [{'code': '000001.SZ'}]}
        self.scope.write_text(json.dumps(self.data))
        self.raw = self.scope.read_bytes()
        self.first = '603001.SH'
        self.second = '603002.SH'
        self.fake_source = self.root / 'source'
        self.fake_source.write_text('Synthetic issuer disclosure')

    def at(self, days=0):
        return (self.now + timedelta(days=days)).isoformat()

    def create_scan(self, source, asof='20261127', codes=None):
        if codes is None:
            codes = [self.first, self.second]
        source.mkdir(parents=True)
        (source / 'summary.json').write_text(json.dumps({
            'decision_at': self.at(), 'research_coverage': {
                'scope_epoch': 'epoch', 'asof': asof, 'universe': 5000,
                'outside_backlog': 4000, 'outside_batch': len(codes)}}))
        (source / 'research-batch.jsonl').write_text(''.join(
            json.dumps({'code': c, 'name': 'fixture ' + c, 'channels': ['TREND']}) + '\n'
            for c in codes))
        return source

    def register(self, **kw):
        return rw.register(self.state, self.create_scan(self.root / 'first-discovery', **kw))

    def assign(self, run='weekly'):
        return rw.assign(self.state, load(self.scope), run)

    def record(self, code, result, kind='research'):
        return rw.record(self.state, self.scope, 'weekly', {
            'code': code, 'kind': kind, 'result': {
                'reviewer': 'synthetic', 'reviewed_at': self.at(), **result}})

    def watch(self, **kw):
        s = self.fake_source
        return {'state': 'watch', 'reason': 'fixture thesis', 'business_logic': 'fixture', 'risk': 'fixture',
                'price_condition': 'no price conclusion', 'invalidation': 'fixture invalidation',
                'next_review': self.at(5), 'milestones': [{'description': 'verify', 'at': self.at(31)}],
                'sources': [{'url': 'https://example.invalid/issuer', 'path': str(s),
                             'sha256': hashlib.sha256(s.read_bytes()).hexdigest(),
                             'published_at': self.at(-1), 'fetched_at': self.at()}], **kw}

    def test_discovery_is_usable_when_forward_fails(self):
        from mt1 import parallel_cycle
        panel = self.root / 'panel'
        panel.mkdir()
        (panel / 'sessions.json').write_text('["20261127"]')
        sweep = self.state / 'sweeps/2026-11-27'
        sweep.mkdir(parents=True)
        (sweep / 'daily_basic.json').write_text('[]')

        def parallel(state, panel, out, inbox):
            self.create_scan(out)
            return {}

        with patch.object(parallel_cycle, 'collect'), patch.object(parallel_cycle, 'run_parallel', parallel), \
                patch.object(parallel_cycle, 'close_review'), \
                patch('mt1.forward.run', side_effect=RuntimeError('forward failed')):
            with self.assertRaisesRegex(RuntimeError, 'forward failed'):
                parallel_cycle.cycle(self.state, 'sunday', panel)
        plan = self.assign()
        self.assertEqual([i['code'] for i in plan['items']], [self.first, self.second])
        self.assertFalse(Path(plan['registered_scan']['batch']).with_name('cycle.json').exists())

    def test_latest_pointer_and_occurrence_are_independent(self):
        ready = self.register()
        first = self.assign()
        older = self.create_scan(self.root / 'older', '20261126', [self.second])
        self.assertEqual(rw.register(self.state, older), ready)
        source = self.create_scan(self.root / 'newer', '20261130', [self.second])
        rw.register(self.state, source)
        self.assertEqual(first, self.assign())
        self.assertEqual(self.assign('tomorrow')['registered_scan']['source_run_id'], 'newer')
        self.data['scope_epoch'] = 'new'
        self.scope.write_text(json.dumps(self.data))
        self.assertIsNone(self.assign()['registered_scan'])
        self.assertFalse(self.assign()['items'])

    def test_record_then_report_actual_watch_and_idempotency(self):
        self.register()
        self.assign()
        pending = rw.report(self.state, self.scope, 'weekly')
        self.assertEqual((pending['completed'], pending['unrecorded']), (0, 2))
        with self.assertRaisesRegex(ValueError, 'not assigned'):
            self.record('000001.SZ', self.watch())
        with self.assertRaisesRegex(ValueError, 'signoff'):
            self.record(self.first, self.watch(state='recommended', valuation='fixture'))
        result = self.watch()
        event = self.record(self.first, result)
        self.assertEqual(self.record(self.first, result), event)
        with self.assertRaisesRegex(ValueError, 'idempotency key'):
            self.record(self.first, {**result, 'reason': 'changed'})
        value = rw.report(self.state, self.scope, 'weekly')
        self.assertEqual((value['completed'], value['unrecorded']), (1, 1))
        self.assertIn('进入／维持研究观察', rw.render(value))
        self.assertIn('https://example.invalid/issuer', rw.render(value))
        self.assertIn(self.first, load(self.scope)['candidates'])
        self.assertEqual(self.scope.read_bytes(), self.raw)
        self.assertFalse(event['final_buy'])
        self.assertEqual([r['code'] for r in self.assign('next')['items']], [self.second])

    def test_pending_and_parked_are_not_rejections_or_completed(self):
        self.register()
        self.assign()
        init = {'action': 'start', 'reason': 'actually started', 'open_gaps': ['issuer detail'],
                'next_action': 'original disclosure', 'due': self.at(2)}
        start = self.record(self.first, init, 'task')
        self.assertEqual(start['task']['status'], 'active')
        self.assertEqual(rw.report(self.state, self.scope, 'weekly')['items'][0]['status'], 'started')
        partial = {'state': 'pending', 'research_outcome': 'data_blocked', 'reason': 'source unavailable',
                   'gap_or_exit_basis': 'direct issuer unavailable', 'next_action': 'try release',
                   'check_at': self.at(2)}
        self.record(self.first, partial)
        hold = {'action': 'block', 'reason': 'site unavailable', 'disposition_basis': 'archived error',
                'next_action': 'filing retrieval', 'trigger_key': 'filing',
                'trigger_condition': 'original statement released', 'check_at': self.at(3)}
        saved = self.record(self.first, hold, 'task')
        self.assertEqual(self.record(self.first, hold, 'task'), saved)
        value = rw.report(self.state, self.scope, 'weekly')
        self.assertEqual((value['items'][0]['status'], value['completed']), ('blocked', 0))
        self.assertIn('补证受阻', rw.render(value))
        self.assertNotIn('研究后不合格', rw.render(value))

    def test_new_selection_does_not_replace_old_due_task(self):
        self.register()
        self.assign()
        self.record(self.first, {'state': 'pending', 'research_outcome': 'partially_researched',
                                 'reason': 'fixture', 'gap_or_exit_basis': 'valuation open',
                                 'next_action': 'compare margins', 'check_at': self.at(1)})
        value = self.assign('next')
        self.assertEqual([(r['code'], r['kind']) for r in value['items']],
                         [(self.first, 'review'), (self.second, 'new')])

    def test_missing_scan_is_explicit_in_empty_report(self):
        self.assign()
        self.assertIn('暂无已登记的发现批次', rw.render(rw.report(self.state, self.scope, 'weekly')))

    def test_only_current_consumers_are_wired_idempotently(self):
        for name in sorted(RESEARCH_WORK):
            body = wire_research(name, 'existing prompt')
            self.assertEqual(wire_research(name, body), body)
            self.assertTrue(body.endswith('existing prompt'))
            for required in ('research-work assign', 'research-work record', 'research-work report'):
                self.assertIn(required, body)
        self.assertEqual(wire_research('morning-market-brief', 'not touched'), 'not touched')


if __name__ == '__main__':
    unittest.main()
