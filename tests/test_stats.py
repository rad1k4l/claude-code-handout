import subprocess
import sys
import unittest

from support import STATS, Session, TempDirCase, clean_env, load_module


class VerdictLineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = load_module('worklog_stats', STATS)

    def verdicts(self, line):
        return [(m.group(1), m.group(2).lower(), m.group(3) or '') for m in self.stats.VERDICT.finditer(line)]

    def test_plain_line(self):
        self.assertEqual(self.verdicts(' Explore: accepted, step: fixed by me (wrong check), worker: redone (missed a file), browser: rejected (no data)'),
                         [('Explore', 'accepted', ''), ('step', 'fixed by me', 'wrong check'), ('worker', 'redone', 'missed a file'),
                          ('browser', 'rejected', 'no data')])

    def test_markdown_around_names_and_verdicts(self):
        self.assertEqual(self.verdicts(' `step`: accepted; **worker**: `rejected` (why)'), [('step', 'accepted', ''), ('worker', 'rejected', 'why')])
        self.assertEqual(self.verdicts(' `step: Accepted`'), [('step', 'accepted', '')])

    def test_names_with_a_dash_and_plugin_agents(self):
        self.assertEqual(self.verdicts(' general-purpose: accepted, my-plugin:reviewer: redone'),
                         [('general-purpose', 'accepted', ''), ('my-plugin:reviewer', 'redone', '')])

    def test_other_words_are_not_verdicts(self):
        self.assertEqual(self.verdicts(' step: done, worker: fine'), [])


class SummaryTest(TempDirCase):
    def setUp(self):
        super().setUp()
        s = self.s = Session(self.path('worklog'), cwd='/work/shop')
        s.prompt('first task')
        s.agent_stop('agent0001aaaaaa', 'Explore')
        s.agent('agent0001aaaaaa', 'Explore', description='find the routes')
        s.edit('/work/shop/routes.php', agent_id='agent0002bbbbbb', agent_type='step')
        s.agent_stop('agent0002bbbbbb', 'step')
        s.agent('agent0002bbbbbb', 'step', description='add the roles', brief='BRIEF OF THE STEP', report='REPORT OF THE STEP')
        s.edit('/work/shop/routes.php')
        s.stop('Done.\n\n**Hand-outs:** `Explore`: accepted, step: fixed by me (sign-in check removed)')
        s.prompt('second task', prompt_id='p2')
        s.agent_failure('worker')
        s.agent('agent0003cccccc', 'worker', status='async_launched', model='claude-sonnet-5-6', description='in the background')
        s.agent_stop('agent0003cccccc', 'worker', model='claude-sonnet-5-6', report='BACKGROUND REPORT')
        s.edit('/home/u/.claude-handout/default/WORKERS.md', old_string='x', new_string='- step drops the sign-in check, 1 of 1')
        s.stop('Hand-outs: worker: accepted')

    def stats(self, *args, **env):
        env.setdefault('WORKLOG_DIR', self.s.base)
        done = subprocess.run([sys.executable, STATS] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(**env))
        return done.returncode, done.stdout.decode('utf-8'), done.stderr.decode('utf-8')

    def row(self, out, start):
        return next(line for line in out.splitlines() if line.startswith(start)).split()

    def test_summary(self):
        code, out, err = self.stats()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('Hand-outs: 4, ', out)
        self.assertIn('in 2 requests of the user', out)
        # columns after the name: n ok fixed redo rej ? same failed
        self.assertEqual(self.row(out, 'Explore / haiku-5-5 / medium')[5:13], ['1', '1', '0', '0', '0', '0', '0', '0'])
        self.assertEqual(self.row(out, 'step / haiku-5-5 / medium')[5:13], ['1', '0', '1', '0', '0', '0', '1', '0'])
        self.assertEqual(self.row(out, 'worker / sonnet-5-6 / medium')[5:13], ['1', '1', '0', '0', '0', '0', '0', '0'])
        self.assertEqual(self.row(out, 'worker / ? / ?')[5:13], ['1', '0', '0', '0', '0', '1', '0', '1'])
        self.assertIn('opus-5-6 / medium / master', out)
        self.assertIn('SUSPECTS: 2 ', out)
        self.assertIn('fixed by me (sign-in check removed); master edited routes.php', out)
        self.assertIn('status failed', out)
        self.assertIn('CHANGES OF THE EXPERIENCE FILE: 1', out)
        self.assertIn('step drops the sign-in check, 1 of 1', out)

    @staticmethod
    def field(name, value):
        return '%-16s %s' % (name, value)

    def test_background_handout_is_completed_by_its_report(self):
        handout = next(h for h in self.s.records('handout') if h['agent'] == 'worker')
        code, out, _err = self.stats('show', handout['id'])
        self.assertEqual(code, 0)
        self.assertIn(self.field('status', 'completed'), out)
        self.assertIn('BACKGROUND REPORT', out)
        self.assertIn(self.field('verdict', 'accepted'), out)

    def test_show(self):
        handout = next(h for h in self.s.records('handout') if h['agent'] == 'step')
        code, out, _err = self.stats('show', handout['id'])
        self.assertEqual(code, 0)
        for text in ('===== TASK OF THE USER\nfirst task', '===== BRIEF\nBRIEF OF THE STEP', '===== REPORT OF THE WORKER\nREPORT OF THE STEP',
                     self.field('verdict', 'fixed by me'), self.field('why', 'sign-in check removed'), self.field('same_files', ['routes.php']),
                     '===== HOW THE TURN ENDED'):
            self.assertIn(text, out.replace('\r\n', '\n'))

    def test_show_unknown_id(self):
        code, _out, err = self.stats('show', 'no-such-id')
        self.assertEqual(code, 1)
        self.assertIn('no hand-out with this id', err)

    def test_filters(self):
        self.assertIn('Hand-outs: 4, ', self.stats('--project', 'SHOP')[1])
        code, _out, err = self.stats('--project', 'other')
        self.assertEqual(code, 1)
        self.assertIn('no hand-outs', err)
        self.assertEqual(self.stats('--since', '2999-01-01')[0], 1)

    def test_dir_option_wins_over_the_variable(self):
        code, out, _err = self.stats('--dir', self.s.base, WORKLOG_DIR=self.path('nowhere'))
        self.assertEqual(code, 0)
        self.assertIn('Hand-outs: 4, ', out)

    def test_empty_log(self):
        done = subprocess.run([sys.executable, STATS, '--dir', self.path('empty')], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env())
        self.assertEqual(done.returncode, 1)
        self.assertIn(b'no hand-outs', done.stderr)


if __name__ == '__main__':
    unittest.main()
