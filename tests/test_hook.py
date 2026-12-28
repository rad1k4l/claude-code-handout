import json
import os
import subprocess
import sys
import unittest

from support import HOOK, KIT, Session, TempDirCase, TRANSCRIPT_COST, clean_env, load_module

ROUTES = '/proj/routes.php'


class HandoutTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.s = Session(self.path('worklog'))

    def one_handout(self, final='All done.\nHand-outs: step: fixed by me (the sign-in check was removed)'):
        """A worker in the foreground changes a file, then the master edits the same file and ends the turn."""
        s = self.s
        s.prompt('Добавь роли к маршрутам панели')
        s.edit(ROUTES, agent_id='agent0001a1b2c3', agent_type='step')
        s.agent_stop('agent0001a1b2c3', 'step')
        s.agent('agent0001a1b2c3', 'step', brief='Add roles to the routes in routes.php', report='Added roles. Tests pass.')
        s.edit(ROUTES)
        s.stop(final)

    def test_handout_keeps_who_what_and_how_much(self):
        self.one_handout()
        (h,) = self.s.records('handout')
        self.assertEqual((h['agent'], h['by'], h['by_model'], h['by_effort']), ('step', 'master', 'claude-opus-5-6', 'medium'))
        self.assertEqual((h['model'], h['effort'], h['status'], h['background']), ('claude-haiku-5-5', 'medium', 'completed', False))
        self.assertEqual(h['brief'], 'Add roles to the routes in routes.php')
        self.assertEqual(h['report'], 'Added roles. Tests pass.')
        self.assertEqual(h['task'], 'Добавь роли к маршрутам панели')        # text that is not ASCII survives
        self.assertEqual((h['seconds'], h['tool_uses'], h['n_in_request'], h['request_id']), (42.0, 7, 1, 'p1'))
        self.assertEqual(h['files_changed'], [ROUTES])
        self.assertEqual(h['project'], '/proj')
        self.assertTrue(h['id'].endswith('-a1b2c3'))

    def test_handout_counts_tokens_and_price_from_the_worker_transcript(self):
        self.one_handout()
        (h,) = self.s.records('handout')
        self.assertEqual(h['requests'], 2)                                   # three lines, two API requests
        self.assertEqual(h['max_context'], 41010)
        self.assertEqual(h['tokens'], {'in': 1010, 'cache_write': 3000, 'cache_read': 70000, 'out': 2000})
        self.assertAlmostEqual(h['cost_est_usd'], TRANSCRIPT_COST)
        self.assertEqual(h['tool_calls'], {'Bash': 1, 'Edit': 1})
        self.assertEqual(h['shell'], ['php artisan test'])
        self.assertEqual(h['tool_errors'], 1)

    def test_turn_end_keeps_the_verdict_and_the_edits_of_the_master(self):
        self.one_handout()
        (h,) = self.s.records('handout')
        (end,) = self.s.records('turn_end')
        self.assertEqual(end['handouts'], [h['id']])
        self.assertEqual((end['master_edits_after_handout'], end['master_files']), (1, [ROUTES]))
        self.assertIn('Hand-outs: step: fixed by me', end['final'])
        self.assertEqual((end['request_id'], end['n'], end['model'], end['effort']), ('p1', 1, 'claude-opus-5-6', 'medium'))

    def test_edits_of_the_master_before_the_handout_do_not_count(self):
        s = self.s
        s.prompt('task')
        s.edit(ROUTES)
        s.agent_stop('agent0002d4e5f6', 'Explore')
        s.agent('agent0002d4e5f6', 'Explore')
        s.stop('Hand-outs: Explore: accepted')
        (end,) = s.records('turn_end')
        self.assertEqual((end['master_edits_after_handout'], end['master_files']), (0, []))

    def test_a_turn_without_handouts_leaves_no_log(self):
        s = self.s
        s.prompt('fix a typo')
        s.edit('/proj/readme.md')
        s.stop('Fixed.')
        self.assertEqual(s.log(), [])

    def test_only_the_first_handout_of_a_request_carries_the_task(self):
        s = self.s
        s.prompt('a large task')
        for n, agent_id in enumerate(('agent0003aaaaaa', 'agent0004bbbbbb'), 1):
            s.agent_stop(agent_id, 'step')
            s.agent(agent_id, 'step')
        first, second = s.records('handout')
        self.assertEqual((first['n_in_request'], second['n_in_request']), (1, 2))
        self.assertEqual(first['task'], 'a large task')
        self.assertNotIn('task', second)

    def test_a_handout_made_by_a_subagent_names_it(self):
        s = self.s
        s.prompt('task')
        s.agent_stop('agent0005cccccc', 'step')
        s.agent('agent0005cccccc', 'step', by=('agent0009parent', 'worker'))
        (h,) = s.records('handout')
        self.assertEqual(h['by'], 'worker')

    def test_asked_model_is_kept(self):
        s = self.s
        s.prompt('task')
        s.agent_stop('agent0006dddddd', 'worker', model='claude-opus-5-6')
        s.agent('agent0006dddddd', 'worker', model='claude-opus-5-6', asked_model='opus')
        (h,) = s.records('handout')
        self.assertEqual((h['asked_model'], h['model']), ('opus', 'claude-opus-5-6'))

    def test_a_worker_without_a_readable_transcript_still_gets_its_tokens(self):
        s = self.s
        s.prompt('task')
        s.agent_stop('agent0007eeeeee', 'step', transcript=False)
        s.agent('agent0007eeeeee', 'step')
        (h,) = s.records('handout')
        self.assertEqual((h['tokens']['in'], h['tokens']['out']), (1, 2))
        self.assertNotIn('cost_est_usd', h)

    def test_failed_handout(self):
        s = self.s
        s.prompt('task')
        s.agent_failure('worker')
        (h,) = s.records('handout_failed')
        self.assertEqual((h['agent'], h['status'], h['error']), ('worker', 'failed', 'the agent could not start'))
        self.assertTrue(h['id'].endswith('-ailed1'))


class BackgroundTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.s = Session(self.path('worklog'))

    def background(self, **tool_input):
        s = self.s
        s.prompt('task')
        s.agent('agentbg01ffffff', 'worker', status='async_launched', model='claude-sonnet-5-6', **tool_input)
        s.stop('The worker is running.')
        s.edit('/proj/a.py', agent_id='agentbg01ffffff', agent_type='worker')
        s.agent_stop('agentbg01ffffff', 'worker', model='claude-sonnet-5-6', report='Background report.')
        s.prompt('<task-notification>\n<status>completed</status>\n</task-notification>', prompt_id='p-auto', notification=True)
        s.stop('Hand-outs: worker: accepted')

    def test_report_of_a_background_worker_arrives_as_handout_done(self):
        self.background()
        (h,) = self.s.records('handout')
        (done,) = self.s.records('handout_done')
        self.assertEqual((h['status'], h['background'], h['report']), ('async_launched', True, ''))
        self.assertNotIn('requests', h)                                      # nothing to count yet at the start
        self.assertEqual(done['id'], h['id'])
        self.assertEqual((done['report'], done['agent'], done['model'], done['effort']),
                         ('Background report.', 'worker', 'claude-sonnet-5-6', 'medium'))
        self.assertEqual(done['files_changed'], ['/proj/a.py'])
        self.assertEqual(done['requests'], 2)
        self.assertGreaterEqual(done['seconds'], 0)

    def test_run_in_background_flag_also_marks_it(self):
        self.background(run_in_background=True)
        self.assertEqual(len(self.s.records('handout_done')), 1)

    def test_is_async_alone_marks_it(self):
        s = self.s
        s.prompt('task')
        s.event('PostToolUse', tool_name='Agent', tool_input={'subagent_type': 'step', 'prompt': 'the brief'},
                tool_response={'isAsync': True, 'agentId': 'agentbg02aaaaaa'}, tool_use_id='toolu_x')
        s.agent_stop('agentbg02aaaaaa', 'step')
        (h,) = s.records('handout')
        self.assertTrue(h['background'])
        self.assertEqual(len(s.records('handout_done')), 1)

    def test_a_notification_continues_the_same_request(self):
        self.background()
        first, second = self.s.records('turn_end')
        self.assertEqual((first['n'], second['n']), (1, 2))
        self.assertEqual((first['request_id'], second['request_id']), ('p1', 'p1'))
        self.assertIn('worker: accepted', second['final'])


class OtherRecordsTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.s = Session(self.path('worklog'))

    def test_change_of_the_experience_file_is_logged(self):
        s = self.s
        s.prompt('review')
        s.edit('/home/u/.claude-handout/default/WORKERS.md', old_string='- old line', new_string='- new line, 3 of 5')
        s.edit('/home/u/.claude-handout/default/WORKERS.md', tool='Write', content='# Workers\nwhole file')
        edit, write = s.records('experience')
        self.assertEqual((edit['by'], edit['removed'], edit['added'], edit['tool']), ('master', '- old line', '- new line, 3 of 5', 'Edit'))
        self.assertEqual((write['removed'], write['added']), ('', '# Workers\nwhole file'))

    def test_experience_edit_is_not_an_edit_of_the_master_after_a_handout(self):
        s = self.s
        s.prompt('task')
        s.agent_stop('agent0010aaaaaa', 'step')
        s.agent('agent0010aaaaaa', 'step')
        s.edit('/home/u/.claude-handout/default/WORKERS.md', old_string='a', new_string='b')
        s.stop('Hand-outs: step: accepted')
        (end,) = s.records('turn_end')
        self.assertEqual(end['master_edits_after_handout'], 0)

    def test_followup(self):
        s = self.s
        s.prompt('task')
        s.event('PostToolUse', tool_name='SendMessage', tool_input={'to': 'agent0011', 'message': 'the test still fails'}, tool_response={})
        (f,) = s.records('followup')
        self.assertEqual((f['request_id'], f['by'], f['input']['message']), ('p1', 'master', 'the test still fails'))

    def test_session_end_removes_the_notes_of_the_session(self):
        s = self.s
        s.prompt('task')
        state = os.path.join(s.base, 'state')
        self.assertEqual(len(os.listdir(state)), 1)
        s.end()
        self.assertEqual(os.listdir(state), [])

    def test_other_tools_and_events_are_ignored(self):
        s = self.s
        s.event('PostToolUse', tool_name='Bash', tool_input={'command': 'ls'}, tool_response={})
        s.event('PreToolUse', tool_name='Agent', tool_input={})
        self.assertFalse(os.path.exists(os.path.join(s.base, 'log')))

    def test_broken_input_is_swallowed(self):
        for data in (b'', b'not json', b'[1, 2]', b'\xff\xfe'):
            done = subprocess.run([sys.executable, '-I', HOOK, 'Stop'], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=clean_env(WORKLOG_DIR=self.path('worklog')))
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'', b''))
        self.assertFalse(os.path.exists(self.path('worklog')))

    def test_debug_keeps_raw_payloads(self):
        done = subprocess.run([sys.executable, '-I', HOOK, 'Stop'], input=b'{"session_id": "s"}', stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=clean_env(WORKLOG_DIR=self.path('worklog'), WORKLOG_DEBUG='1'))
        self.assertEqual(done.returncode, 0)
        (name,) = os.listdir(self.path('worklog', 'debug'))
        with open(self.path('worklog', 'debug', name), encoding='utf-8') as f:
            self.assertEqual(json.loads(f.readline()), {'event': 'Stop', 'payload': {'session_id': 's'}})


class LogTextOffTest(TempDirCase):
    def test_texts_are_replaced_by_their_length(self):
        base = self.path('worklog')
        os.makedirs(base)
        with open(os.path.join(base, 'config.json'), 'w', encoding='utf-8') as f:
            json.dump({'log_text': False}, f)
        s = Session(base)
        s.prompt('a secret task')
        s.agent_stop('agent0012bbbbbb', 'step')
        s.agent('agent0012bbbbbb', 'step', brief='a secret brief', report='a secret report')
        s.edit('/x/WORKERS.md', old_string='secret old', new_string='secret new')
        s.stop('Here is what the secret code does.\n\nHand-outs: step: accepted\n\nMore secret words.')
        with open(os.path.join(base, 'log', os.listdir(os.path.join(base, 'log'))[0]), encoding='utf-8') as f:
            self.assertNotIn('secret', f.read())
        with open(os.path.join(base, 'state', os.listdir(os.path.join(base, 'state'))[0]), encoding='utf-8') as f:
            self.assertNotIn('secret', f.read())
        (h,) = s.records('handout')
        self.assertEqual((h['brief_chars'], h['report_chars']), (len('a secret brief'), len('a secret report')))
        self.assertNotIn('task', h)
        self.assertAlmostEqual(h['cost_est_usd'], TRANSCRIPT_COST)             # the numbers stay
        (end,) = s.records('turn_end')
        self.assertEqual(end['final'], 'Hand-outs: step: accepted')


class PriceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.pop('WORKLOG_DIR', None)
        cls.hook = load_module('worklog_hook', HOOK)

    def test_defaults_in_the_hook_are_the_shipped_config(self):
        with open(os.path.join(KIT, 'worklog', 'config.json'), encoding='utf-8') as f:
            shipped = json.load(f)
        shipped.pop('_about')
        self.assertEqual(shipped, self.hook.DEFAULT_CONFIG)

    def test_long_context_of_haiku_costs_five_times_more(self):
        cost = self.hook.request_cost
        self.assertAlmostEqual(cost('claude-haiku-5-5', 100000, 0, 0, 0, 0), 0.01)
        self.assertAlmostEqual(cost('claude-haiku-5-5', 100001, 0, 0, 0, 0), 0.05000050)
        self.assertAlmostEqual(cost('claude-haiku-5-5', 1, 0, 0, 100000, 1000), 5 * (0.1 + 1000 + 500) / 1e6)

    def test_prices_of_the_other_models(self):
        cost = self.hook.request_cost
        self.assertAlmostEqual(cost('claude-opus-5-6', 1000000, 0, 0, 0, 0), 4.0)
        self.assertAlmostEqual(cost('claude-opus-5-6', 0, 0, 1000000, 0, 0), 8.0)      # written to the one hour cache
        self.assertAlmostEqual(cost('claude-sonnet-5-6', 0, 1000000, 0, 0, 0), 2.5)    # written to the five minute cache
        self.assertAlmostEqual(cost('claude-fable-5-2[1m]', 0, 0, 0, 1000000, 1000000), 40.2)
        self.assertIsNone(cost('some-local-model', 1000, 0, 0, 0, 1000))
        self.assertIsNone(cost(None, 1000, 0, 0, 0, 1000))

    def test_verdict_part(self):
        part = self.hook.verdict_part
        self.assertEqual(part('text\nHand-outs: step: accepted'), 'Hand-outs: step: accepted')
        self.assertEqual(part('no verdict here'), '')
        self.assertEqual(part('Hand-outs: a: accepted\n\nmore'), 'Hand-outs: a: accepted')


if __name__ == '__main__':
    unittest.main()
