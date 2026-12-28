"""Synthetic growth histories, never open a user's database."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from database import connect
from service import Assistant
from service_types import DomainError

D = '2026-01-01'
PLAN = dict(motivation='表达想法', ease='一句即可', anchor='被询问时',
            core='表达', minimum='一句观点', ideal='附理由', helpers=['做笔记'])


class GrowthTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.api = Assistant(Path(tmp.name)/'test.db')

    def start(self, key='start', **kw):
        args = dict(request_key=key, action='start', today=D, reason='练习',
                    plan=PLAN, direction='沟通', authorized=True, confirmed=True)
        return self.api.change_growth_goal(**(args | kw))

    def get(self, today=D, **kw):
        return self.api.get_growth_goal(today=today, **kw)

    def args(self, key, today=D):
        g = self.get(today)['goal']
        return dict(request_key=key, today=today, goal_id=g['id'],
                    expected_version=g['version'], authorized=True)

    def change(self, action, key, today=D, **kw):
        args = self.args(key, today) | dict(action=action, confirmed=True, reason='调整')
        return self.api.change_growth_goal(**(args | kw))

    def test_retry_undo(self):
        r = self.start()
        self.assertEqual(self.start(), r)
        with self.assertRaises(DomainError):
            self.start(reason='其他')
        self.api.undo('undo', r['operation_id'])
        self.assertIsNone(self.get()['goal'])
        self.start('again')

    def test_race(self):
        def attempt(key):
            try:
                self.start(key)
                return 1
            except ValueError:
                return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, ['one', 'two'])), 1)

    def test_versions(self):
        with self.assertRaises(ValueError):
            self.start(plan=PLAN | dict(anchor=' '))
        self.start()
        self.change('pause', 'pause')
        with self.assertRaises(ValueError):
            self.start('new')
        with self.assertRaises(ValueError):
            self.change('resume', 'bad', expected_version=1)
        self.change('resume', 'resume')
        self.change('revise', 'lower', plan=PLAN | dict(minimum='一个词'))
        self.assertEqual(self.get('2026-01-02')['effective']['payload']['plan']['minimum'], '一个词')
        g = self.change('end', 'end')['goal']
        self.assertEqual(len(self.get(goal_id=g['id'])['revisions']), 5)

    def test_delegation_and_atomic_restore(self):
        first = self.start()['goal']
        delegation = dict(confirmed=False, feedback='长期受阻', delegated_basis='允许更换',
                          low_impact=True)
        for invalid in [dict(conflict=True), dict(low_impact=False), dict(feedback=None)]:
            with self.assertRaises(ValueError):
                self.change('switch', 'bad', direction='写作', plan=PLAN, **(delegation | invalid))
        self.change('switch', 'switch', direction='写作', plan=PLAN, **delegation)
        with self.assertRaises(ValueError):
            self.change('restore', 'bad', restore_id=first['id'], restore_version=1)
        self.assertEqual(self.get()['goal']['direction'], '写作')
        self.change('restore', 'restore', restore_id=first['id'], restore_version=2)
        self.assertEqual(self.get()['goal']['id'], first['id'])

    def test_resources(self):
        self.assertFalse(self.api.inventory())
        self.api.record_owned('watch', name='手表')
        self.api.create_rule('rule', content='优先复用')
        before = self.api.inventory(), self.api.rules(active_only=True)
        self.start()
        for strategy, available in [('manual', '手表未授权'), ('existing', '授权摘要'),
                                    ('compare', '比较配置与购买'), ('proposal', '需要接口'),
                                    ('defer', '维护成本过高')]:
            resources = dict(question='睡前状态', available=available, gap='缺少趋势',
                             strategy=strategy, rationale=before[1][0]['content'])
            self.change('revise', strategy, plan=PLAN | dict(resources=resources))
            self.assertEqual(self.get()['effective']['payload']['plan']['resources'], resources)
        self.assertEqual(before, (self.api.inventory(), self.api.rules(active_only=True)))

    def record(self, key, day=D, **kw):
        args = self.args(key, kw.pop('today', day))
        args.update(day=day, source='user', observed_at=day, summary='虚构反馈')
        return self.api.record_growth_practice(**(args | kw))

    def test_practice(self):
        start = self.start()
        r = self.record('a', level='minimum_met', feeling='开心')
        self.assertEqual(r, self.record('a', level='minimum_met', feeling='开心'))
        self.assertEqual(r['record']['payload']['level'], 'minimum_met')
        self.assertNotIn('effect', r['record']['payload'])
        with self.assertRaises(ValueError):
            self.api.undo('undo', start['operation_id'])
        self.change('revise', 'new', plan=PLAN | dict(helpers=[]))
        self.record('b', today='2026-01-02', helper='做笔记', level='missed', day_version=1)
        r = self.record('c', today='2026-01-02', level='missed', day_version=2,
                        summary='仅发现屏幕亮起', source='authorized_summary', disputed=True)
        self.assertEqual(r['record']['revision_id'], start['revision']['id'])
        data = r['record']['payload']
        self.assertEqual(data['level'], 'minimum_met')
        self.assertEqual(data['disputed'], ['level'])
        self.assertEqual(data['helpers']['做笔记']['level'], 'missed')
        r = self.record('d', today='2026-01-02', level='ideal', source='correction', day_version=3)
        self.assertEqual(r['record']['payload']['feeling'], '开心')
        self.assertEqual(r['record']['payload']['disputed'], [])
        with self.assertRaises(ValueError):
            self.record('e', '2026-01-02', helper='做笔记')
        with closing(connect(self.api.path)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM growth_evidence').fetchone()[0], 4)

    def test_prompt_and_privacy(self):
        self.start()
        with self.assertRaises(ValueError):
            self.record('private', authorized=False)
        self.assertIsNone(self.get()['today'])
        self.assertFalse(self.get()['prompts']['practice'])
        self.assertTrue(self.get(stage_confirmed=True)['prompts']['practice'])
        def send(key, outcome):
            return self.api.record_growth_prompt(**self.args(key), stage_confirmed=True,
                                                 kind='practice', outcome=outcome)
        send('once', 'asked')
        with self.assertRaises(ValueError):
            send('again', 'asked')
        send('stop', 'declined')
        self.assertFalse(self.get('2026-01-02', stage_confirmed=True)['prompts']['practice'])
        self.change('pause', 'p')
        self.assertFalse(self.get('2026-01-10')['prompts']['review'])

    def report(self, end='2026-01-07', start=D):
        return self.api.get_growth_review(goal_id=self.get(end)['goal']['id'],
                                          today=end, start=start, end=end)

    def test_statistics_by_version(self):
        self.start()
        self.assertIsNone(self.report()['minimum_rate'])
        levels = ['ideal', 'ideal', 'minimum_only', 'partial', 'no_opportunity']
        for i, level in enumerate(levels, 1):
            self.record(str(i), f'2026-01-0{i}', level=level)
        self.change('pause', 'p', '2026-01-06')
        self.change('resume', 'r', '2026-01-07')
        r = self.report()
        self.assertEqual((r['opportunities'], r['minimum'], r['ideal']), (4, 3, 2))
        self.assertEqual(r['counts']['unknown'], 1)
        self.assertEqual(r['counts']['paused'], 1)
        self.assertEqual(len(r['by_revision']), 3)
        self.record('miss', '2026-01-07', level='missed')
        self.assertEqual(self.report()['minimum_rate'], 0.6)

    def test_evidence_and_corrections(self):
        self.start()
        self.record('a', level='minimum_met', feeling='紧张', effect='敢于表达')
        r = self.report()
        self.assertEqual((r['minimum'], r['ideal']), (1, 0))
        args = dict(start=D, end=r['end'], basis=r['basis'], action_result='已发言',
                    effect='更主动', overall='未知', hypothesis='动机不足',
                    assessment='uncertain', counterevidence='临时会议', advice='加难', decision='维持')
        saved = self.api.save_growth_review(**self.args('save', r['end']), **args)
        args.update(review_id=saved['id'], review_version=1, assessment='rejected')
        self.api.save_growth_review(**self.args('reject', r['end']), **args)
        self.assertEqual(self.report()['reports'][0]['payload']['assessment'], 'rejected')
        self.assertEqual(self.get()['goal']['version'], 1)
        self.record('more', '2026-01-02', level='ideal')
        self.assertTrue(self.report()['reports'][0]['stale'])
        with self.assertRaisesRegex(ValueError, '依据'):
            self.api.save_growth_review(**self.args('retry', r['end']), **args)

    def test_early_periodic_and_skip(self):
        self.start()
        self.assertFalse(self.get('2026-01-07')['prompts']['review'])
        self.assertTrue(self.get('2026-01-08')['prompts']['review'])
        self.record('light', feeling='困')
        self.assertFalse(self.get()['prompts']['review'])
        self.record('event', '2026-01-02', trigger='blocked', barrier='没机会')
        self.assertTrue(self.get('2026-01-02')['prompts']['review'])
        day = '2026-01-08'
        self.api.record_growth_prompt(**self.args('ask', day), kind='review', outcome='asked')
        self.assertFalse(self.get(day)['prompts']['review'])
        self.api.record_growth_prompt(**self.args('skip', day), kind='review', outcome='skipped')
        self.assertFalse(self.get('2026-01-09')['prompts']['review'])
        self.assertTrue(self.get('2026-01-15')['prompts']['review'])

    def test_trends(self):
        self.start(direction='睡眠', plan=PLAN | dict(core='放远手机'))
        for i, minutes in enumerate([375, 400], 1):
            self.record(str(i), f'2026-01-0{i}', source='authorized_summary',
                        metric='睡眠', unit='分钟', value=minutes, overall='精力未知')
        r = self.report()
        self.assertEqual([e['payload']['value'] for e in r['evidence']], [375, 400])
        self.assertTrue(r['insufficient'])
        self.assertNotIn('score', r)

    def test_midday_revision_needs_evidence(self):
        first = self.start()['revision']
        self.change('revise', 'change', '2026-01-02', plan=PLAN | dict(minimum='简单一句'))
        with self.assertRaisesRegex(ValueError, '确认实践'):
            self.record('uncertain', '2026-01-02', level='partial')
        self.record('confirmed', '2026-01-02', today='2026-01-03', level='partial',
                    revision_id=first['id'])
        self.assertEqual(self.report()['daily'][1]['revision_id'], first['id'])

    def test_ended_interval_not_in_denominator(self):
        g = self.start()['goal']
        self.change('end', 'end', '2026-01-02')
        self.api.change_growth_goal(request_key='restore', today='2026-01-06', reason='重启',
                                    action='restore', authorized=True, confirmed=True,
                                    restore_id=g['id'], restore_version=2)
        self.assertEqual([d['day'] for d in self.report()['daily']], [D, '2026-01-06', '2026-01-07'])

    def test_undo_correction_recalculates(self):
        self.start()
        self.record('day', level='partial')
        result = self.record('correction', source='correction', day_version=1, level='ideal')
        self.assertEqual(self.report()['minimum'], 1)
        self.api.undo('undo', result['operation_id'])
        r = self.report()
        self.assertEqual(r['minimum'], 0)
        self.assertEqual(len(r['evidence']), 1)

    def test_nested_fields_and_consent(self):
        with self.assertRaises(ValueError):
            self.start(plan=PLAN | dict(db='forbidden'))
        with self.assertRaises(ValueError):
            self.start(confirmed=False, low_impact=True, delegated_basis='trust', feedback='ok')
        with self.assertRaises(ValueError):
            self.start(authorized=False)
        self.assertIsNone(self.get()['goal'])
