#!/usr/bin/env python3
"""Installer of the hand-out kit for Claude Code.

    python install.py                 install or update (shows the changes and asks first)
    python install.py --dry-run       only show what would change
    python install.py --status        what is installed, what you changed, what is missing
    python install.py --uninstall     take the kit out; the log and WORKERS.md stay

It works on one Claude Code configuration folder: --config-dir, or the variable CLAUDE_CONFIG_DIR, or ~/.claude.
One file goes elsewhere: the experience file WORKERS.md, to ~/.claude-handout/<name>/, because Claude Code does not
let a session change files under .claude. A file you changed after the install is never overwritten: the new default
is put into worklog/defaults/ instead (--force overwrites, after a backup). Needs Python 3.8 or later and nothing else.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

KIT_NAME = 'claude-code-handout'
KIT_VERSION = '1.0.0'
REPO = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.join(REPO, 'kit')

# Paths are the same inside kit/ and inside the configuration folder, with one exception: the experience file.
# Claude Code does not let a session change files under .claude, and this file is meant to be changed by the
# master and by the review, so it lives in a folder of its own outside the configuration folder.
EXPERIENCE = 'worklog/WORKERS.md'
EXPERIENCE_HOME = '.claude-handout'             # in the home folder; one folder inside it per configuration folder
FILES = (
    'agents/Explore.md',
    'agents/step.md',
    'agents/worker.md',
    'agents/browser.md',
    'skills/worklog-review/SKILL.md',
    'worklog/worklog_hook.py',
    'worklog/worklog_stats.py',
    'worklog/config.json',
    EXPERIENCE,
)
KEPT_ON_UNINSTALL = (EXPERIENCE,)               # the experience belongs to the user
RULE = 'rule.md'                                # goes into CLAUDE.md, between the two marks below
MANIFEST = 'worklog/install.json'
DEFAULTS = 'worklog/defaults'
BACKUPS = 'worklog/backups'
HOOK_SCRIPT = 'worklog/worklog_hook.py'
HOOK_MARK = 'worklog_hook.py'                   # a hook whose command names this file is one of ours
ENV = (('CLAUDE_CODE_SUBAGENT_MODEL', 'sonnet'), ('CLAUDE_CODE_SUBAGENT_EFFORT', 'medium'))
HOOKS = (       # event, matcher, timeout in seconds
    ('UserPromptSubmit', None, 10),
    ('PostToolUse', 'Agent|SendMessage', 30),
    ('PostToolUse', 'Edit|Write|NotebookEdit', 10),
    ('PostToolUseFailure', 'Agent', 30),
    ('SubagentStop', None, 30),
    ('Stop', None, 15),
    ('SessionEnd', None, 10),
)
BLOCK_BEGIN = ('<!-- handout:begin - rules of the hand-out scheme (%s). Edit them freely: a reinstall keeps your changes. -->' % KIT_NAME)
BLOCK_END = '<!-- handout:end -->'
BLOCK_RE = re.compile(r'<!-- handout:begin.*?-->\n?(.*?)\n?<!-- handout:end -->', re.S)


class Abort(Exception):
    pass


class Step(object):
    """One line of the plan. `mark`: + create, ~ change, = nothing to do, ! left as it is, - remove."""

    def __init__(self, mark, target, note='', run=None):
        self.mark, self.target, self.note, self.run = mark, target, note, run


# ---------------------------------------------------------------------------------------------- files and text

def posix(path):
    return path.replace('\\', '/')


def sha(text):
    return hashlib.sha256(text.replace('\r\n', '\n').encode('utf-8')).hexdigest()


def read_user_file(path):
    """Text of a file of the user, with what is needed to write it back the same way: (text, byte order mark, newline)."""
    with open(path, 'rb') as f:
        raw = f.read()
    bom = raw.startswith(b'\xef\xbb\xbf')
    try:
        text = raw[3:].decode('utf-8') if bom else raw.decode('utf-8')
    except UnicodeDecodeError:
        raise Abort('%s is not UTF-8 text; nothing was changed' % posix(path))
    newline = '\r\n' if '\r\n' in text else '\n'
    return text.replace('\r\n', '\n'), bom, newline


def write_file(path, text, bom=False, newline='\n'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = text.replace('\r\n', '\n').replace('\n', newline).encode('utf-8')
    tmp = path + '.handout-tmp'
    with open(tmp, 'wb') as f:
        f.write((b'\xef\xbb\xbf' if bom else b'') + data)
    os.replace(tmp, path)


def read_or_none(path):
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as f:
        return f.read().decode('utf-8-sig', 'replace').replace('\r\n', '\n')


def remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass


def remove_dir_if_empty(path):
    try:
        os.rmdir(path)
    except OSError:
        pass


class Backups(object):
    """Copies of files taken before they are changed: worklog/backups/<time>/<same relative path>."""

    def __init__(self, config_dir):
        self.config_dir = config_dir
        self.folder = os.path.join(config_dir, BACKUPS, time.strftime('%Y%m%d-%H%M%S'))
        self.used = False

    def save(self, rel, source=None):
        source = source or os.path.join(self.config_dir, rel)
        if os.path.isfile(source):
            target = os.path.join(self.folder, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)
            self.used = True


# ---------------------------------------------------------------------------------------------- the kit

def default_experience(config_dir):
    """~/.claude-handout/<name>/WORKERS.md, where <name> tells the configuration folders of one machine apart."""
    name = os.path.basename(os.path.normpath(config_dir)).lstrip('.')
    if name in ('', 'claude'):
        name = 'default'
    return os.path.join(os.path.expanduser('~'), EXPERIENCE_HOME, name, 'WORKERS.md')


def experience_path(config_dir, manifest, asked=None):
    """The experience file: the folder named on the command line, else where an earlier install put it, else the default."""
    if asked:
        return os.path.join(os.path.abspath(os.path.expanduser(asked)), 'WORKERS.md')
    return manifest.get('experience') or default_experience(config_dir)


def target(config_dir, rel, experience):
    return experience if rel == EXPERIENCE else os.path.join(config_dir, rel)


def shown(rel, experience):
    return posix(experience) if rel == EXPERIENCE else rel


def context(config_dir, python, experience):
    return {'WORKLOG_DIR': posix(os.path.join(config_dir, 'worklog')), 'WORKERS_MD': posix(experience), 'PYTHON': posix(python)}


def kit_text(rel, ctx):
    with open(os.path.join(KIT, rel), 'rb') as f:
        text = f.read().decode('utf-8').replace('\r\n', '\n')
    if rel.endswith('.md'):
        for key, value in ctx.items():
            text = text.replace('{{%s}}' % key, value)
    return text


def pick_python(asked):
    """The interpreter the hooks will run with, and a warning about it if there is one."""
    if asked:
        if not (os.path.isfile(asked) or shutil.which(asked)):
            raise Abort('--python %s: no such program' % asked)
        return asked, None
    exe = sys.executable
    if not exe:
        raise Abort('cannot tell where this Python is; pass --python PATH')
    warning = None
    if sys.prefix != getattr(sys, 'base_prefix', sys.prefix):       # a virtual environment
        base = getattr(sys, '_base_executable', None)
        if base and os.path.isfile(base) and os.path.abspath(base) != os.path.abspath(exe):
            exe = base
        else:
            warning = 'this Python belongs to a virtual environment: if it is removed, the log stops. Pass --python PATH to name another one.'
    return exe, warning


def load_manifest(config_dir):
    try:
        with open(os.path.join(config_dir, MANIFEST), encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------------------------- settings.json

def load_settings(config_dir):
    path = os.path.join(config_dir, 'settings.json')
    if not os.path.isfile(path):
        return {}, False, '\n', False
    text, bom, newline = read_user_file(path)
    try:
        settings = json.loads(text) if text.strip() else {}
    except ValueError as e:
        raise Abort('%s is not valid JSON (%s); fix it first, nothing was changed' % (posix(path), e))
    if not isinstance(settings, dict):
        raise Abort('%s does not hold a JSON object; nothing was changed' % posix(path))
    if 'hooks' in settings and not isinstance(settings['hooks'], dict):
        raise Abort('"hooks" in %s is not an object; nothing was changed' % posix(path))
    if 'env' in settings and not isinstance(settings['env'], dict):
        raise Abort('"env" in %s is not an object; nothing was changed' % posix(path))
    permissions = settings.get('permissions')
    if permissions is not None and not (isinstance(permissions, dict) and isinstance(permissions.get('allow', []), list)):
        raise Abort('"permissions" in %s does not have the usual shape; nothing was changed' % posix(path))
    return settings, bom, newline, True


def dump_settings(settings):
    return json.dumps(settings, indent=2, ensure_ascii=False) + '\n'


def path_rule(tool, path):
    """A permission rule that lets a session use one tool on one file outside the project without asking.
    `~/...` when the file is under the home folder, else an absolute path: `//` and the path in POSIX form
    (Claude Code turns C:\\Users into /c/Users before it matches). An Edit rule also covers the Write tool."""
    full = os.path.abspath(path)
    home = os.path.abspath(os.path.expanduser('~'))
    if os.path.normcase(full).startswith(os.path.normcase(home) + os.sep):
        return '%s(~/%s)' % (tool, posix(full[len(home) + 1:]))
    drive, rest = os.path.splitdrive(full)
    if drive:
        return '%s(//%s%s)' % (tool, drive[0].lower(), posix(rest))
    return '%s(/%s)' % (tool, posix(full))


def shell_command(parts):
    if os.name == 'nt':
        return ' '.join('"%s"' % p if re.search(r'\s', p) else p for p in parts)
    return ' '.join(shlex.quote(p) for p in parts)


def hook_handler(python, script, event, timeout, form):
    """exec form: Claude Code starts the program itself, no shell and no quoting. shell form: one command line."""
    if form == 'exec':
        return {'type': 'command', 'command': python, 'args': ['-I', script, event], 'timeout': timeout}
    return {'type': 'command', 'command': shell_command([python, '-I', script, event]), 'timeout': timeout}


def is_ours(handler):
    if not isinstance(handler, dict):
        return False
    return HOOK_MARK in str(handler.get('command', '')) or any(HOOK_MARK in str(a) for a in handler.get('args') or [])


def our_handlers(settings):
    found = []
    hooks = settings.get('hooks')
    for event, groups in (hooks.items() if isinstance(hooks, dict) else []):
        for group in groups if isinstance(groups, list) else []:
            for handler in (group.get('hooks') or []) if isinstance(group, dict) else []:
                if is_ours(handler):
                    found.append((event, handler))
    return found


def remove_our_hooks(settings):
    hooks = settings.get('hooks')
    if not isinstance(hooks, dict):
        return 0
    removed = 0
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            handlers = group.get('hooks') if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                kept_groups.append(group)
                continue
            kept = [h for h in handlers if not is_ours(h)]
            removed += len(handlers) - len(kept)
            if len(kept) == len(handlers):
                kept_groups.append(group)
            elif kept:
                kept_groups.append(dict(group, hooks=kept))
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    if removed and not hooks:
        del settings['hooks']
    return removed


def add_our_hooks(settings, python, script, form):
    hooks = settings.setdefault('hooks', {})
    for event, matcher, timeout in HOOKS:
        group = {'matcher': matcher} if matcher else {}
        group['hooks'] = [hook_handler(python, script, event, timeout, form)]
        hooks.setdefault(event, []).append(group)


# ---------------------------------------------------------------------------------------------- install

def plan_files(config_dir, ctx, manifest, force, backups, experience):
    steps = []
    installed = dict(manifest.get('files') or {})
    for rel in FILES:
        new = kit_text(rel, ctx)
        path = target(config_dir, rel, experience)
        name = shown(rel, experience)
        default_copy = os.path.join(config_dir, DEFAULTS, rel)
        current = read_or_none(path)
        was = installed.get(rel)

        def write(rel=rel, path=path, new=new, default_copy=default_copy, save=False):
            if save:
                backups.save(rel, path)
            write_file(path, new)
            remove_file(default_copy)

        def keep(new=new, default_copy=default_copy):
            write_file(default_copy, new)

        if current is None:
            if was and not force:
                steps.append(Step('!', name, 'you removed it; not restored (--force restores it)'))
            else:
                installed[rel] = sha(new)
                steps.append(Step('+', name, '', write))
        elif sha(current) == sha(new):
            installed[rel] = sha(new)
            steps.append(Step('=', name, '', lambda default_copy=default_copy: remove_file(default_copy)))
        elif was and sha(current) == was:
            installed[rel] = sha(new)
            steps.append(Step('~', name, 'newer default', write))
        elif force:
            installed[rel] = sha(new)
            steps.append(Step('~', name, 'overwritten; your version goes to %s/' % BACKUPS, lambda write=write: write(save=True)))
        elif was:
            steps.append(Step('!', name, 'changed by you, kept; the new default is in %s/%s' % (DEFAULTS, rel), keep))
        else:
            steps.append(Step('!', name, 'was there before and is not from this kit, kept; the kit version is in %s/%s' % (DEFAULTS, rel), keep))
    return steps, installed


def plan_rule(config_dir, ctx, manifest, force, backups):
    """The rules of the master: a block at the end of CLAUDE.md, between two marks."""
    rule = kit_text(RULE, ctx).strip()
    block = BLOCK_BEGIN + '\n' + rule + '\n' + BLOCK_END
    path = os.path.join(config_dir, 'CLAUDE.md')
    default_copy = os.path.join(config_dir, DEFAULTS, RULE)
    text, bom, newline = read_user_file(path) if os.path.isfile(path) else ('', False, '\n')
    found = BLOCK_RE.search(text)
    was = manifest.get('rule')

    def write(new_text, save=True):
        if save:
            backups.save('CLAUDE.md')
        write_file(path, new_text, bom, newline)
        remove_file(default_copy)

    if not found:
        if was and not force:
            return Step('!', 'CLAUDE.md', 'you removed the rules of the scheme; not restored (--force restores them)'), was
        new_text = (text.rstrip('\n') + '\n\n' if text.strip() else '') + block + '\n'
        return Step('+', 'CLAUDE.md', 'rules of the master added at the end', lambda: write(new_text)), sha(rule)
    current = found.group(1).strip()
    replaced = text[:found.start()] + block + text[found.end():]
    if sha(current) == sha(rule):
        return Step('=', 'CLAUDE.md', 'rules of the master', lambda: remove_file(default_copy)), sha(rule)
    if (was and sha(current) == was) or force:
        note = 'rules of the master: newer default' if was and sha(current) == was else 'rules of the master overwritten; your version goes to %s/' % BACKUPS
        return Step('~', 'CLAUDE.md', note, lambda: write(replaced)), sha(rule)
    return Step('!', 'CLAUDE.md', 'rules of the master changed by you, kept; the new default is in %s/%s' % (DEFAULTS, RULE),
                lambda: write_file(default_copy, rule + '\n')), was


def plan_settings(config_dir, python, form, manifest, no_env, backups, experience, edit_permission):
    settings, bom, newline, existed = load_settings(config_dir)
    before = json.loads(json.dumps(settings))
    steps = []
    script = posix(os.path.join(config_dir, HOOK_SCRIPT))
    old = len(our_handlers(settings))
    remove_our_hooks(settings)
    add_our_hooks(settings, posix(python), script, form)
    hooks_changed = settings.get('hooks') != before.get('hooks')
    steps.append(Step('~' if hooks_changed and old else '+' if hooks_changed else '=', 'settings.json',
                      'hooks of the log: %d events, %s form, run by %s' % (len(HOOKS), form, posix(python))))
    env_added = dict(manifest.get('env') or {})
    if no_env:
        steps.append(Step('!', 'settings.json', 'env left alone (--no-env)'))
    else:
        for key, value in ENV:
            current = (settings.get('env') or {}).get(key)
            if current is None:
                settings.setdefault('env', {})[key] = value
                env_added[key] = value
                steps.append(Step('+', 'settings.json', 'env %s=%s' % (key, value)))
            elif current == value:
                steps.append(Step('=', 'settings.json', 'env %s=%s' % (key, value)))
            else:
                env_added.pop(key, None)
                steps.append(Step('!', 'settings.json', 'env %s is already %s, kept (the scheme was measured with %s)' % (key, current, value)))
    # The master reads WORKERS.md before the first hand-out of a session, and the master and the review change it.
    # The file is outside the project, so without these rules Claude Code would ask every time, and refuse where
    # nobody can answer. Each rule names this one file and nothing else.
    wanted = [path_rule('Read', experience)]
    if edit_permission:
        wanted.append(path_rule('Edit', experience))
    allow = (settings.get('permissions') or {}).get('allow') or []
    for old_rule in manifest.get('permissions') or []:
        if old_rule not in wanted and old_rule in allow:
            allow.remove(old_rule)
            steps.append(Step('-', 'settings.json', 'permission %s' % old_rule))
    for rule in wanted:
        if rule in allow:
            steps.append(Step('=', 'settings.json', 'permission %s' % rule))
        else:
            allow = settings.setdefault('permissions', {}).setdefault('allow', [])
            allow.append(rule)
            what = 'change without asking' if rule.startswith('Edit') else 'read without asking'
            steps.append(Step('+', 'settings.json', 'permission %s (%s, this one file)' % (rule, what)))
    if not edit_permission:
        steps.append(Step('!', 'settings.json', 'no permission to change WORKERS.md (--no-edit-permission): Claude Code will ask each time'))
    if settings != before or not existed:
        def write():
            backups.save('settings.json')
            write_file(os.path.join(config_dir, 'settings.json'), dump_settings(settings), bom, newline)
        steps[0].run = write
    return steps, env_added, wanted


def print_plan(title, steps):
    print(title)
    for s in steps:
        print('  %s %-34s %s' % (s.mark, s.target, s.note))
    print('  (+ create, ~ change, = nothing to do, ! left as it is, - remove)')


def confirm(args, question):
    if args.yes:
        return True
    nobody = 'nobody can answer the question here; run again with --yes, or with --dry-run to only look'
    if not sys.stdin or not sys.stdin.isatty():
        raise Abort(nobody)
    try:
        return input(question + ' [y/N] ').strip().lower() in ('y', 'yes')
    except EOFError:
        print()
        raise Abort(nobody)


def install(config_dir, args):
    python, warning = pick_python(args.python)
    form = args.hook_form if args.hook_form != 'auto' else ('exec' if os.name == 'nt' else 'shell')
    manifest = load_manifest(config_dir)
    experience = experience_path(config_dir, manifest, args.experience_dir)
    if '.claude' in os.path.normpath(experience).split(os.sep)[:-1]:
        raise Abort('%s is under a folder named .claude: Claude Code does not let a session change files there, so the '
                    'experience could never be updated. Name another folder with --experience-dir' % posix(experience))
    ctx = context(config_dir, python, experience)
    backups = Backups(config_dir)
    file_steps, files = plan_files(config_dir, ctx, manifest, args.force, backups, experience)
    rule_step, rule_hash = plan_rule(config_dir, ctx, manifest, args.force, backups)
    settings_steps, env_added, permissions = plan_settings(config_dir, python, form, manifest, args.no_env, backups, experience,
                                                           not args.no_edit_permission)
    steps = file_steps + [rule_step] + settings_steps

    print_plan('%s %s -> %s' % (KIT_NAME, KIT_VERSION, posix(config_dir)), steps)
    if not os.path.isdir(config_dir):
        print('  note: this folder does not exist yet and will be created. Is it the configuration folder of your Claude Code?')
    if warning:
        print('  note: ' + warning)
    if args.dry_run:
        print('Dry run: nothing was changed.')
        return 0
    if not confirm(args, 'Apply?'):
        print('Nothing was changed.')
        return 1
    for s in steps:
        if s.run:
            s.run()
    new_manifest = {'kit': KIT_NAME, 'version': KIT_VERSION, 'installed_at': manifest.get('installed_at') or time.strftime('%Y-%m-%dT%H:%M:%S'),
                    'updated_at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'python': posix(python), 'hook_form': form,
                    'files': files, 'rule': rule_hash, 'env': env_added, 'permissions': permissions, 'experience': posix(experience)}
    write_file(os.path.join(config_dir, MANIFEST), json.dumps(new_manifest, indent=2) + '\n')
    remove_dir_tree_if_empty(os.path.join(config_dir, DEFAULTS))
    if backups.used:
        print('Backups of the changed files: %s' % posix(backups.folder))
    stats = shell_command([posix(python), ctx['WORKLOG_DIR'] + '/worklog_stats.py'])
    print('\nDone. Next:\n'
          '  1. Restart Claude Code: running sessions keep their old agents and hooks.\n'
          '  2. Work as usual. The master hands work to Explore, step, worker and browser and ends such a turn with a line "Hand-outs: ...".\n'
          '  3. After a week or two run /worklog-review in a session, or look at the numbers yourself:\n'
          '       %s\n'
          '  The effort of the master sets most of the price: the scheme was measured with /effort medium.' % stats)
    return 0


def remove_dir_tree_if_empty(path):
    for folder, _dirs, _files in os.walk(path, topdown=False):
        remove_dir_if_empty(folder)


# ---------------------------------------------------------------------------------------------- uninstall

def uninstall(config_dir, args):
    manifest = load_manifest(config_dir)
    installed = manifest.get('files') or {}
    experience = experience_path(config_dir, manifest, args.experience_dir)
    backups = Backups(config_dir)
    steps = []
    for rel in FILES:
        path = target(config_dir, rel, experience)
        name = shown(rel, experience)
        current = read_or_none(path)
        was = installed.get(rel)
        if current is None:
            continue
        if rel in KEPT_ON_UNINSTALL:
            if was:
                steps.append(Step('!', name, 'your experience, kept'))
        elif was and (sha(current) == was or args.force):
            steps.append(Step('-', name, '', lambda path=path: remove_file(path)))
        elif was:
            steps.append(Step('!', name, 'changed by you, kept (--force removes it)'))
        else:
            steps.append(Step('!', name, 'not from this kit, kept'))

    claude_md = os.path.join(config_dir, 'CLAUDE.md')
    if os.path.isfile(claude_md):
        text, bom, newline = read_user_file(claude_md)
        found = BLOCK_RE.search(text)
        if found:
            rest = (text[:found.start()].rstrip('\n') + '\n' + text[found.end():].lstrip('\n')).strip('\n')

            def drop_rule():
                backups.save('CLAUDE.md')
                if rest.strip():
                    write_file(claude_md, rest + '\n', bom, newline)
                else:
                    remove_file(claude_md)
            steps.append(Step('-', 'CLAUDE.md', 'rules of the master', drop_rule))

    settings, bom, newline, existed = load_settings(config_dir)
    if existed:
        before = json.loads(json.dumps(settings))
        removed = remove_our_hooks(settings)
        if removed:
            steps.append(Step('-', 'settings.json', 'hooks of the log (%d)' % removed))
        for key, value in (manifest.get('env') or {}).items():
            env = settings.get('env') or {}
            if env.get(key) == value:
                del env[key]
                steps.append(Step('-', 'settings.json', 'env %s=%s' % (key, value)))
            elif key in env:
                steps.append(Step('!', 'settings.json', 'env %s is now %s, kept' % (key, env[key])))
        if 'env' in settings and not settings['env'] and before.get('env'):
            del settings['env']
        allow = (settings.get('permissions') or {}).get('allow')
        for rule in manifest.get('permissions') or []:
            if isinstance(allow, list) and rule in allow:
                allow.remove(rule)
                steps.append(Step('-', 'settings.json', 'permission %s' % rule))
        if isinstance(allow, list) and not allow and (before.get('permissions') or {}).get('allow'):
            del settings['permissions']['allow']
            if not settings['permissions']:
                del settings['permissions']
        if settings != before:
            def write_settings():
                backups.save('settings.json')
                write_file(os.path.join(config_dir, 'settings.json'), dump_settings(settings), bom, newline)
            next(s for s in steps if s.target == 'settings.json' and s.mark == '-').run = write_settings

    def clean():
        shutil.rmtree(os.path.join(config_dir, DEFAULTS), ignore_errors=True)
        shutil.rmtree(os.path.join(config_dir, 'worklog', 'state'), ignore_errors=True)
        remove_file(os.path.join(config_dir, MANIFEST))
        remove_dir_if_empty(os.path.join(config_dir, 'skills', 'worklog-review'))
        remove_dir_if_empty(os.path.join(config_dir, 'worklog'))

    if not steps and not manifest:
        print('%s is not installed in %s' % (KIT_NAME, posix(config_dir)))
        return 0
    print_plan('Removing %s from %s' % (KIT_NAME, posix(config_dir)), steps)
    print('  The log (worklog/log), the backups and WORKERS.md stay: delete the folder worklog and %s yourself if you do not need them.'
          % posix(os.path.dirname(experience)))
    if args.dry_run:
        print('Dry run: nothing was changed.')
        return 0
    if not confirm(args, 'Remove?'):
        print('Nothing was changed.')
        return 1
    for s in steps:
        if s.run:
            s.run()
    clean()
    if backups.used:
        print('Backups of the changed files: %s' % posix(backups.folder))
    print('Removed. Restart Claude Code.')
    return 0


# ---------------------------------------------------------------------------------------------- status

def claude_version():
    try:
        out = subprocess.run(['claude', '--version'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                             shell=(os.name == 'nt'))
        return out.stdout.decode('utf-8', 'replace').strip().splitlines()[0]
    except Exception:
        return None


def status(config_dir):
    manifest = load_manifest(config_dir)
    installed = manifest.get('files') or {}
    experience = experience_path(config_dir, manifest)
    print('%s in %s' % (KIT_NAME, posix(config_dir)))
    if manifest:
        print('  version %s, installed %s, updated %s' % (manifest.get('version'), manifest.get('installed_at'), manifest.get('updated_at')))
    else:
        print('  no install record (%s): the kit is not installed here' % MANIFEST)
    for rel in FILES:
        current = read_or_none(target(config_dir, rel, experience))
        was = installed.get(rel)
        if current is None:
            state = 'missing' if was else 'not installed'
        elif not was:
            state = 'there, but not from this kit'
        else:
            state = 'installed' if sha(current) == was else 'changed by you'
        print('  %-34s %s' % (rel, state))

    text = read_or_none(os.path.join(config_dir, 'CLAUDE.md')) or ''
    found = BLOCK_RE.search(text)
    was = manifest.get('rule')
    state = 'missing' if not found else 'installed' if was and sha(found.group(1).strip()) == was else 'changed by you'
    print('  %-34s %s' % ('CLAUDE.md, rules of the master', state))

    notes = []
    try:
        settings = load_settings(config_dir)[0]
    except Abort as e:
        settings = {}
        notes.append(str(e))
    handlers = our_handlers(settings)
    events = sorted({event for event, _h in handlers})
    print('  %-34s %s' % ('settings.json, hooks of the log', '%d of %d events' % (len(events), len({e for e, _m, _t in HOOKS})) if handlers else 'missing'))
    for _event, handler in handlers[:1]:
        program = handler['command'] if handler.get('args') else (shlex.split(str(handler.get('command', '')), posix=(os.name != 'nt')) or [''])[0].strip('"')
        ok = os.path.isfile(program) or bool(shutil.which(program))
        print('  %-34s %s%s' % ('  run by', program, '' if ok else '   NOT FOUND: run the installer again'))
    env = settings.get('env') or {}
    for key, value in ENV:
        print('  %-34s %s' % ('settings.json, env ' + key, env.get(key, 'not set (the scheme uses %s)' % value)))
    allow = (settings.get('permissions') or {}).get('allow') or []
    for tool, without in (('Read', 'Claude Code asks before the master reads it'), ('Edit', 'Claude Code asks before each change')):
        print('  %-34s %s' % ('settings.json, %s of WORKERS.md' % tool.lower(), 'allowed' if path_rule(tool, experience) in allow else 'not allowed: ' + without))

    log_dir = os.path.join(config_dir, 'worklog', 'log')
    files = sorted(f for f in os.listdir(log_dir) if f.endswith('.jsonl')) if os.path.isdir(log_dir) else []
    handouts = 0
    size = 0
    for name in files:
        path = os.path.join(log_dir, name)
        size += os.path.getsize(path)
        with open(path, encoding='utf-8', errors='replace') as f:
            handouts += sum(1 for line in f if '"type": "handout"' in line)
    print('  %-34s %s' % ('log', '%d hand-outs in %d files, %.1f MB' % (handouts, len(files), size / 1e6) if files else 'empty'))
    workers = read_or_none(experience)
    print('  %-34s %s' % ('WORKERS.md', posix(experience)))
    if workers and workers.strip():
        last = [line for line in workers.splitlines() if line.strip()][-1]
        print('  %-34s %s' % ('  its last line', last[:90]))
    print('  %-34s %s' % ('Claude Code', claude_version() or 'not on PATH'))

    high = sorted('%s=%s' % (model, s.get('effortLevel')) for model, s in (settings.get('modelSettings') or {}).items()
                  if isinstance(s, dict) and s.get('effortLevel') in ('xhigh', 'max'))
    if high:
        notes.append('modelSettings in settings.json sets a high effort (%s). The effort of the master sets most of the '
                     'price of a chain; the scheme was measured with the master at medium.' % ', '.join(high))
    for n in notes:
        print('  note: ' + n)
    return 0


# ---------------------------------------------------------------------------------------------- command line

def parse_args(argv):
    p = argparse.ArgumentParser(description='Install, update, check or remove the hand-out kit in a Claude Code configuration folder.')
    p.add_argument('--config-dir', help='the configuration folder; by default the variable CLAUDE_CONFIG_DIR, or ~/.claude')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--status', action='store_true', help='show what is installed and change nothing')
    mode.add_argument('--uninstall', action='store_true', help='remove the kit; the log and WORKERS.md stay')
    p.add_argument('--dry-run', action='store_true', help='show what would change and stop')
    p.add_argument('-y', '--yes', action='store_true', help='do not ask before changing')
    p.add_argument('--force', action='store_true', help='overwrite (or with --uninstall remove) files you changed, after a backup')
    p.add_argument('--no-env', action='store_true', help='do not set the default model and effort of subagents in settings.json')
    p.add_argument('--experience-dir', help='the folder for WORKERS.md; by default ~/%s/<name of the configuration folder>. '
                                            'It must not be under a folder named .claude' % EXPERIENCE_HOME)
    p.add_argument('--no-edit-permission', action='store_true',
                   help='do not let sessions change WORKERS.md without asking: Claude Code will then ask you before each change')
    p.add_argument('--python', help='the Python that will run the log hook; by default the one running this installer')
    p.add_argument('--hook-form', choices=('auto', 'exec', 'shell'), default='auto',
                   help='how the hook is started: exec (no shell; default on Windows), shell (one command line; default elsewhere)')
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    config_dir = os.path.abspath(os.path.expanduser(args.config_dir or os.environ.get('CLAUDE_CONFIG_DIR') or '~/.claude'))
    try:
        if args.status:
            return status(config_dir)
        if args.uninstall:
            return uninstall(config_dir, args)
        return install(config_dir, args)
    except Abort as e:
        print('error: %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
