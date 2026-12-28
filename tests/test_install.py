import json
import os
import re
import subprocess
import sys
import unittest

from support import INSTALL, KIT, TempDirCase, clean_env, load_module

installer = load_module('install', INSTALL)
SETTINGS_BEFORE = {
    'model': 'opus',
    'env': {'FOO': '1'},
    'hooks': {
        'PostToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo after-bash'}]}],
        'Notification': [{'hooks': [{'type': 'command', 'command': 'echo ding'}]}],
    },
    'permissions': {'allow': ['Bash(git status)']},
}
CLAUDE_MD_BEFORE = '# My rules\n\n- Be brief.\n'


class as_home(object):
    """Inside the block the home folder is `home`, as it is for the installer the tests start."""

    def __init__(self, home):
        self.home = home

    def __enter__(self):
        self.before = {key: os.environ.get(key) for key in ('HOME', 'USERPROFILE')}
        os.environ.update(HOME=self.home, USERPROFILE=self.home)

    def __exit__(self, *_error):
        for key, value in self.before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class InstallCase(TempDirCase):
    def setUp(self):
        super().setUp()
        self.cfg = self.path('my config')         # a space in the path, on purpose
        self.home = self.path('home')             # the tests never touch the real home folder
        os.makedirs(self.home)
        self.experience = os.path.join(self.home, '.claude-handout', 'my config', 'WORKERS.md')

    def run_installer(self, *args, expect=0):
        done = subprocess.run([sys.executable, INSTALL, '--config-dir', self.cfg] + list(args), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(HOME=self.home, USERPROFILE=self.home))
        out = (done.stdout + done.stderr).decode('utf-8', 'replace').replace('\r\n', '\n')
        self.assertEqual(done.returncode, expect, out)
        return out

    def install(self, *args, **kw):
        return self.run_installer('--yes', *args, **kw)

    def uninstall(self, *args, **kw):
        return self.run_installer('--uninstall', '--yes', *args, **kw)

    def rules(self, *tools):
        with as_home(self.home):
            return [installer.path_rule(tool, self.experience) for tool in tools]

    def file(self, rel):
        if rel == installer.EXPERIENCE:
            return self.experience
        return os.path.join(self.cfg, *rel.split('/'))

    def exists(self, rel):
        return os.path.exists(self.file(rel))

    def read(self, rel):
        with open(self.file(rel), 'rb') as f:
            return f.read().decode('utf-8')

    def write(self, rel, text):
        os.makedirs(os.path.dirname(self.file(rel)), exist_ok=True)
        with open(self.file(rel), 'wb') as f:
            f.write(text.encode('utf-8'))

    def settings(self):
        return json.loads(self.read('settings.json'))

    def manifest(self):
        return json.loads(self.read('worklog/install.json'))

    def handlers(self):
        return installer.our_handlers(self.settings())

    def snapshot(self):
        """Every file of the configuration folder and of the home folder, but the time of the last run in the install record."""
        found = {}
        for root in (self.cfg, self.home):
            for folder, _dirs, files in os.walk(root):
                for name in files:
                    path = os.path.join(folder, name)
                    with open(path, 'rb') as f:
                        data = f.read()
                    rel = os.path.relpath(path, self.tmp).replace(os.sep, '/')
                    found[rel] = re.sub(br'"updated_at": "[^"]*"', b'', data) if rel.endswith('worklog/install.json') else data
        return found

    def backup(self, rel):
        folders = sorted(os.listdir(self.file('worklog/backups')))
        return self.read('worklog/backups/%s/%s' % (folders[-1], rel))


class FreshInstallTest(InstallCase):
    def test_everything_is_put_in_place(self):
        out = self.install()
        self.assertIn('Done.', out)
        for rel in installer.FILES:
            self.assertTrue(self.exists(rel), rel)
        with open(os.path.join(KIT, 'agents', 'step.md'), 'rb') as f:
            self.assertEqual(self.read('agents/step.md'), f.read().decode('utf-8').replace('\r\n', '\n'))
        self.assertFalse(self.exists('worklog/defaults'))
        self.assertFalse(self.exists('worklog/backups'))

    def test_paths_of_this_machine_are_filled_in(self):
        self.install()
        worklog = self.cfg.replace('\\', '/') + '/worklog'
        experience = self.experience.replace('\\', '/')
        skill = self.read('skills/worklog-review/SKILL.md')
        rule = self.read('CLAUDE.md')
        self.assertIn(worklog + '/worklog_stats.py', skill)
        self.assertIn(self.manifest()['python'], skill)
        self.assertIn('the experience file: `%s`' % experience, skill)
        self.assertIn('read `%s`' % experience, rule)
        self.assertEqual(self.manifest()['experience'], experience)
        for rel in list(installer.FILES) + ['CLAUDE.md']:
            self.assertNotIn('{{', self.read(rel), rel)

    def test_rules_of_the_master_are_one_marked_block(self):
        self.install()
        rule = self.read('CLAUDE.md')
        self.assertTrue(rule.startswith('<!-- handout:begin'))
        self.assertTrue(rule.endswith('<!-- handout:end -->\n'))
        self.assertEqual(rule.count('# Orchestration'), 1)

    def test_settings_get_the_hooks_and_the_defaults_for_subagents(self):
        self.install()
        settings = self.settings()
        self.assertEqual(sorted(settings['hooks']), ['PostToolUse', 'PostToolUseFailure', 'SessionEnd', 'Stop', 'SubagentStop', 'UserPromptSubmit'])
        self.assertEqual(len(self.handlers()), 7)
        self.assertEqual([g.get('matcher') for g in settings['hooks']['PostToolUse']], ['Agent|SendMessage', 'Edit|Write|NotebookEdit'])
        self.assertEqual(settings['env'], {'CLAUDE_CODE_SUBAGENT_MODEL': 'sonnet', 'CLAUDE_CODE_SUBAGENT_EFFORT': 'medium'})

    def test_experience_file_is_outside_the_configuration_folder(self):
        self.install()
        self.assertTrue(os.path.isfile(self.experience))
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'worklog', 'WORKERS.md')))
        self.assertNotIn('.claude', self.experience.split(os.sep))

    def test_settings_let_sessions_read_and_change_the_experience_file_and_nothing_else(self):
        self.install()
        self.assertEqual(self.rules('Read', 'Edit'), ['Read(~/.claude-handout/my config/WORKERS.md)', 'Edit(~/.claude-handout/my config/WORKERS.md)'])
        self.assertEqual(self.settings()['permissions'], {'allow': self.rules('Read', 'Edit')})
        self.assertEqual(self.manifest()['permissions'], self.rules('Read', 'Edit'))

    def test_no_edit_permission(self):
        out = self.install('--no-edit-permission')
        self.assertIn('Claude Code will ask each time', out)
        self.assertEqual(self.settings()['permissions'], {'allow': self.rules('Read')})
        self.install()
        self.assertEqual(self.settings()['permissions'], {'allow': self.rules('Read', 'Edit')})
        self.install('--no-edit-permission')
        self.assertEqual(self.settings()['permissions'], {'allow': self.rules('Read')})

    def test_experience_dir_is_remembered(self):
        other = self.path('team notes')
        self.install('--experience-dir', other)
        self.assertTrue(os.path.isfile(os.path.join(other, 'WORKERS.md')))
        self.assertFalse(os.path.exists(self.experience))
        before = self.snapshot()
        self.assertEqual(re.findall(r'^  [+~!-] .*$', self.install(), re.M), [])
        self.assertEqual(self.snapshot(), before)
        self.assertIn('team notes/WORKERS.md', self.read('CLAUDE.md'))

    def test_experience_dir_under_dot_claude_is_refused(self):
        out = self.install('--experience-dir', os.path.join(self.home, '.claude', 'notes'), expect=1)
        self.assertIn('under a folder named .claude', out)
        self.assertFalse(os.path.exists(self.cfg))

    def test_install_record(self):
        self.install()
        manifest = self.manifest()
        self.assertEqual((manifest['kit'], manifest['version']), (installer.KIT_NAME, installer.KIT_VERSION))
        self.assertEqual(sorted(manifest['files']), sorted(installer.FILES))
        self.assertEqual(manifest['env'], {'CLAUDE_CODE_SUBAGENT_MODEL': 'sonnet', 'CLAUDE_CODE_SUBAGENT_EFFORT': 'medium'})

    def test_second_run_changes_nothing(self):
        self.install()
        before = self.snapshot()
        out = self.install()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(re.findall(r'^  [+~!-] .*$', out, re.M), [])

    def test_dry_run_changes_nothing(self):
        out = self.run_installer('--dry-run')
        self.assertIn('Dry run', out)
        self.assertIn('will be created', out)
        self.assertFalse(os.path.exists(self.cfg))
        self.install()
        self.write('agents/step.md', 'mine')
        before = self.snapshot()
        self.run_installer('--dry-run', '--force')
        self.run_installer('--uninstall', '--dry-run')
        self.assertEqual(self.snapshot(), before)

    def test_nobody_to_ask_and_no_yes(self):
        out = self.run_installer(expect=1)
        self.assertIn('--yes', out)
        self.assertFalse(os.path.exists(self.cfg))


class ExistingConfigTest(InstallCase):
    def setUp(self):
        super().setUp()
        self.write('settings.json', json.dumps(SETTINGS_BEFORE, indent=2) + '\n')
        self.write('CLAUDE.md', CLAUDE_MD_BEFORE)

    def test_what_was_in_settings_stays(self):
        self.install()
        settings = self.settings()
        self.assertEqual(settings['model'], 'opus')
        self.assertEqual(settings['permissions'], {'allow': ['Bash(git status)'] + self.rules('Read', 'Edit')})
        self.assertEqual(settings['env'], {'FOO': '1', 'CLAUDE_CODE_SUBAGENT_MODEL': 'sonnet', 'CLAUDE_CODE_SUBAGENT_EFFORT': 'medium'})
        self.assertEqual(settings['hooks']['Notification'], SETTINGS_BEFORE['hooks']['Notification'])
        self.assertEqual(settings['hooks']['PostToolUse'][0], SETTINGS_BEFORE['hooks']['PostToolUse'][0])
        self.assertEqual(len(settings['hooks']['PostToolUse']), 3)
        self.assertEqual(json.loads(self.backup('settings.json')), SETTINGS_BEFORE)

    def test_what_was_in_claude_md_stays(self):
        self.install()
        text = self.read('CLAUDE.md')
        self.assertTrue(text.startswith(CLAUDE_MD_BEFORE + '\n<!-- handout:begin'))
        self.assertEqual(self.backup('CLAUDE.md'), CLAUDE_MD_BEFORE)

    def test_uninstall_gives_back_what_was_there(self):
        self.install()
        self.write('worklog/log/2026-12.jsonl', '{"type": "handout"}\n')
        self.write('worklog/WORKERS.md', self.read('worklog/WORKERS.md') + '- a line of my own\n')
        out = self.uninstall()
        self.assertIn('Removed.', out)
        self.assertEqual(self.settings(), SETTINGS_BEFORE)
        self.assertEqual(self.read('CLAUDE.md'), CLAUDE_MD_BEFORE)
        for rel in installer.FILES:
            self.assertEqual(self.exists(rel), rel == 'worklog/WORKERS.md', rel)
        self.assertIn('a line of my own', self.read('worklog/WORKERS.md'))
        self.assertTrue(self.exists('worklog/log/2026-12.jsonl'))
        self.assertFalse(self.exists('worklog/install.json'))
        self.assertFalse(self.exists('skills/worklog-review'))

    def test_env_that_was_set_before_is_kept(self):
        settings = dict(SETTINGS_BEFORE, env={'CLAUDE_CODE_SUBAGENT_MODEL': 'opus'})
        self.write('settings.json', json.dumps(settings))
        out = self.install()
        self.assertIn('CLAUDE_CODE_SUBAGENT_MODEL is already opus', out)
        self.assertEqual(self.settings()['env'], {'CLAUDE_CODE_SUBAGENT_MODEL': 'opus', 'CLAUDE_CODE_SUBAGENT_EFFORT': 'medium'})
        self.uninstall()
        self.assertEqual(self.settings()['env'], {'CLAUDE_CODE_SUBAGENT_MODEL': 'opus'})

    def test_no_env(self):
        self.install('--no-env')
        self.assertEqual(self.settings()['env'], {'FOO': '1'})

    def test_byte_order_mark_and_windows_newlines_are_kept(self):
        self.write('settings.json', '\ufeff' + json.dumps(SETTINGS_BEFORE, indent=2).replace('\n', '\r\n'))
        self.write('CLAUDE.md', '\ufeff' + CLAUDE_MD_BEFORE.replace('\n', '\r\n'))
        self.install()
        for rel in ('settings.json', 'CLAUDE.md'):
            text = self.read(rel)
            self.assertTrue(text.startswith('\ufeff'), rel)
            self.assertEqual(text.count('\n'), text.count('\r\n'), rel)
        self.assertEqual(len(installer.our_handlers(json.loads(self.read('settings.json')[1:]))), 7)

    def test_broken_settings_stop_the_install(self):
        for broken, message in (('{ "model": ', 'not valid JSON'), ('[1]', 'JSON object'), ('{"hooks": []}', 'not an object'),
                                ('{"permissions": {"allow": "Read"}}', 'usual shape')):
            self.write('settings.json', broken)
            out = self.install(expect=1)
            self.assertIn(message, out)
            self.assertIn('nothing was changed', out)
            self.assertEqual(self.read('settings.json'), broken)
            self.assertFalse(self.exists('agents'))
            self.assertEqual(self.read('CLAUDE.md'), CLAUDE_MD_BEFORE)


class YourChangesTest(InstallCase):
    def test_changed_file_is_kept_and_the_default_is_put_aside(self):
        self.install()
        mine = self.read('agents/step.md').replace('model: haiku', 'model: sonnet')
        self.write('agents/step.md', mine)
        out = self.install()
        self.assertIn('changed by you, kept', out)
        self.assertEqual(self.read('agents/step.md'), mine)
        self.assertIn('model: haiku', self.read('worklog/defaults/agents/step.md'))
        self.install('--force')
        self.assertIn('model: haiku', self.read('agents/step.md'))
        self.assertEqual(self.backup('agents/step.md'), mine)
        self.assertFalse(self.exists('worklog/defaults'))

    def test_windows_newlines_alone_are_not_a_change(self):
        self.install()
        self.write('agents/step.md', self.read('agents/step.md').replace('\n', '\r\n'))
        self.assertNotIn('changed by you', self.install())

    def test_removed_file_is_not_restored(self):
        self.install()
        os.remove(self.file('agents/browser.md'))
        out = self.install()
        self.assertIn('you removed it', out)
        self.assertFalse(self.exists('agents/browser.md'))
        self.install('--force')
        self.assertTrue(self.exists('agents/browser.md'))

    def test_file_that_was_there_before_is_kept(self):
        self.write('agents/worker.md', 'my own worker')
        out = self.install()
        self.assertIn('not from this kit, kept', out)
        self.assertEqual(self.read('agents/worker.md'), 'my own worker')
        self.assertNotIn('agents/worker.md', self.manifest()['files'])
        self.assertIn('name: worker', self.read('worklog/defaults/agents/worker.md'))
        self.uninstall()
        self.assertEqual(self.read('agents/worker.md'), 'my own worker')

    def test_rules_changed_by_the_user_are_kept(self):
        self.install()
        mine = self.read('CLAUDE.md').replace('- You plan, hand out work and verify.', '- You plan, hand out work and verify. Ask before a big refactoring.')
        self.write('CLAUDE.md', mine)
        out = self.install()
        self.assertIn('rules of the master changed by you, kept', out)
        self.assertEqual(self.read('CLAUDE.md'), mine)
        self.assertIn('# Orchestration', self.read('worklog/defaults/rule.md'))
        self.install('--force')
        self.assertNotIn('big refactoring', self.read('CLAUDE.md'))
        self.assertEqual(self.backup('CLAUDE.md'), mine)

    def test_rules_removed_by_the_user_are_not_restored(self):
        self.install()
        self.write('CLAUDE.md', 'only mine\n')
        out = self.install()
        self.assertIn('you removed the rules', out)
        self.assertEqual(self.read('CLAUDE.md'), 'only mine\n')
        self.install('--force')
        self.assertIn('# Orchestration', self.read('CLAUDE.md'))
        self.assertTrue(self.read('CLAUDE.md').startswith('only mine\n\n<!-- handout:begin'))

    def test_uninstall_keeps_a_changed_file(self):
        self.install()
        self.write('agents/step.md', 'mine')
        out = self.uninstall()
        self.assertIn('changed by you, kept', out)
        self.assertEqual(self.read('agents/step.md'), 'mine')
        self.assertFalse(self.exists('agents/worker.md'))

    def test_uninstall_of_a_fresh_install_leaves_only_the_experience(self):
        self.install()
        self.uninstall()
        left = sorted(rel for rel in self.snapshot() if '/worklog/backups/' not in rel)
        self.assertEqual(left, ['home/.claude-handout/my config/WORKERS.md', 'my config/settings.json'])
        self.assertEqual(self.settings(), {})

    def test_uninstall_where_nothing_is_installed(self):
        out = self.run_installer('--uninstall', '--yes')
        self.assertIn('is not installed', out)
        self.assertFalse(os.path.exists(self.cfg))


class HookCommandTest(InstallCase):
    PAYLOAD = json.dumps({'session_id': 'abc', 'prompt': 'hello', 'prompt_id': 'p1'}).encode('utf-8')

    def test_exec_form_names_the_program_and_its_arguments(self):
        self.install('--hook-form', 'exec')
        script = self.cfg.replace('\\', '/') + '/worklog/worklog_hook.py'
        for event, handler in self.handlers():
            self.assertEqual(handler['command'], self.manifest()['python'])
            self.assertEqual(handler['args'], ['-I', script, event])

    def test_shell_form_is_one_command_line(self):
        self.install('--hook-form', 'shell')
        for event, handler in self.handlers():
            self.assertNotIn('args', handler)
            self.assertIn('worklog/worklog_hook.py', handler['command'])
            self.assertTrue(handler['command'].endswith(' ' + event))

    def test_another_form_replaces_the_hooks(self):
        self.install('--hook-form', 'exec')
        self.install('--hook-form', 'shell')
        self.assertEqual(len(self.handlers()), 7)
        self.assertEqual([h for _e, h in self.handlers() if 'args' in h], [])

    def test_installed_hook_runs_in_exec_form(self):
        self.install('--hook-form', 'exec')
        handler = dict(self.handlers())['UserPromptSubmit']
        done = subprocess.run([handler['command']] + handler['args'], input=self.PAYLOAD, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env())
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'', b''))
        self.assertEqual(os.listdir(self.file('worklog/state')), ['abc.events'])

    @unittest.skipUnless(os.name == 'posix', 'the shell form is the default only outside Windows')
    def test_installed_hook_runs_in_shell_form(self):
        self.install()
        handler = dict(self.handlers())['UserPromptSubmit']
        self.assertNotIn('args', handler)
        done = subprocess.run(['sh', '-c', handler['command']], input=self.PAYLOAD, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env())
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b'', b''))
        self.assertEqual(os.listdir(self.file('worklog/state')), ['abc.events'])

    def test_unknown_python_is_refused(self):
        out = self.install('--python', self.path('no-such-python'), expect=1)
        self.assertIn('no such program', out)


class StatusTest(InstallCase):
    def test_status(self):
        self.assertIn('the kit is not installed here', self.run_installer('--status'))
        self.install()
        self.write('agents/step.md', 'mine')
        os.remove(self.file('agents/browser.md'))
        self.write('worklog/log/2026-12.jsonl', '{"type": "handout"}\n{"type": "handout_failed"}\n{"type": "handout"}\n')
        out = self.run_installer('--status')
        rows = {line[2:36].strip(): line[36:].strip() for line in out.splitlines() if line.startswith('  ')}
        self.assertEqual(rows['agents/Explore.md'], 'installed')
        self.assertEqual(rows['agents/step.md'], 'changed by you')
        self.assertEqual(rows['agents/browser.md'], 'missing')
        self.assertEqual(rows['CLAUDE.md, rules of the master'], 'installed')
        self.assertEqual(rows['settings.json, hooks of the log'], '6 of 6 events')
        self.assertNotIn('NOT FOUND', out)
        self.assertIn('2 hand-outs in 1 files', rows['log'])
        self.assertEqual(rows['WORKERS.md'], self.experience.replace('\\', '/'))
        self.assertEqual(rows['its last line'], 'Last review: none yet.')
        self.assertEqual(rows['settings.json, read of WORKERS.md'], 'allowed')
        self.assertEqual(rows['settings.json, edit of WORKERS.md'], 'allowed')


class PathRuleTest(unittest.TestCase):
    def test_file_under_the_home_folder(self):
        path = os.path.join(os.path.expanduser('~'), '.claude-handout', 'default', 'WORKERS.md')
        self.assertEqual(installer.path_rule('Read', path), 'Read(~/.claude-handout/default/WORKERS.md)')
        self.assertEqual(installer.path_rule('Edit', path), 'Edit(~/.claude-handout/default/WORKERS.md)')

    @unittest.skipUnless(os.name == 'nt', 'drive letters')
    def test_file_elsewhere_on_windows(self):
        self.assertEqual(installer.path_rule('Edit', 'C:\\Windows\\notes\\WORKERS.md'), 'Edit(//c/Windows/notes/WORKERS.md)')

    @unittest.skipUnless(os.name == 'posix', 'no drive letters')
    def test_file_elsewhere_on_posix(self):
        self.assertEqual(installer.path_rule('Edit', '/opt/notes/WORKERS.md'), 'Edit(//opt/notes/WORKERS.md)')


class ExperienceFolderTest(unittest.TestCase):
    def name(self, config_dir):
        return os.path.basename(os.path.dirname(installer.default_experience(config_dir)))

    def test_one_folder_per_configuration_folder(self):
        home = os.path.expanduser('~')
        self.assertEqual(self.name(os.path.join(home, '.claude')), 'default')
        self.assertEqual(self.name(os.path.join(home, 'profiles', 'personal')), 'personal')
        self.assertEqual(self.name(os.path.join(home, 'profiles', 'team') + os.sep), 'team')
        self.assertEqual(installer.default_experience(os.path.join(home, '.claude')),
                         os.path.join(home, '.claude-handout', 'default', 'WORKERS.md'))


class KitTest(unittest.TestCase):
    def test_kit_has_no_paths_of_one_machine(self):
        for folder, _dirs, files in os.walk(KIT):
            for name in files:
                if not name.endswith(('.md', '.py', '.json')):
                    continue
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    text = f.read()
                self.assertIsNone(re.search(r'[A-Za-z]:[\\/]\w|/Users/|/home/', text), name)

    def test_every_listed_file_is_in_the_kit(self):
        for rel in list(installer.FILES) + [installer.RULE]:
            self.assertTrue(os.path.isfile(os.path.join(KIT, *rel.split('/'))), rel)


if __name__ == '__main__':
    unittest.main()
