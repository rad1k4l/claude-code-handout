"""Helpers of the tests: paths of the kit, a temporary folder, and a made-up Claude Code session that feeds hook
events to worklog_hook.py the way Claude Code does (JSON on stdin, the event name as the argument)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(REPO, 'kit')
HOOK = os.path.join(KIT, 'worklog', 'worklog_hook.py')
STATS = os.path.join(KIT, 'worklog', 'worklog_stats.py')
INSTALL = os.path.join(REPO, 'install.py')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True     # no __pycache__ inside the kit
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ('WORKLOG_DIR', 'WORKLOG_DEBUG', 'CLAUDE_CONFIG_DIR')}
    env.update(extra)
    return env


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='handout-test-')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


def read_jsonl(folder):
    records = []
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                records.extend(json.loads(line) for line in f if line.strip())
    return records


# Two API requests of a worker. The first is stored as two lines with one id, as Claude Code does.
USAGE_1 = {'input_tokens': 1000, 'cache_creation_input_tokens': 2000, 'cache_read_input_tokens': 30000, 'output_tokens': 500,
           'cache_creation': {'ephemeral_5m_input_tokens': 2000, 'ephemeral_1h_input_tokens': 0}}
USAGE_2 = {'input_tokens': 10, 'cache_creation_input_tokens': 1000, 'cache_read_input_tokens': 40000, 'output_tokens': 1500,
           'cache_creation': {'ephemeral_5m_input_tokens': 0, 'ephemeral_1h_input_tokens': 1000}}
# at the prices of claude-haiku-5-5: (1000 + 2000 * 1.25) * 0.10 + 30000 * 0.01 + 500 * 0.50 = 900
#                                    (10 + 1000 * 2) * 0.10 + 40000 * 0.01 + 1500 * 0.50 = 1351, together 2251 / 1e6
TRANSCRIPT_COST = 0.0023


def write_agent_transcript(path, model='claude-haiku-5-5'):
    def assistant(message_id, usage, block):
        return {'type': 'assistant', 'message': {'id': message_id, 'model': model, 'role': 'assistant', 'usage': usage, 'content': [block]}}

    lines = [
        {'type': 'user', 'message': {'role': 'user', 'content': 'the brief'}},
        assistant('msg_1', USAGE_1, {'type': 'thinking', 'thinking': ''}),
        assistant('msg_1', USAGE_1, {'type': 'tool_use', 'id': 't1', 'name': 'Bash', 'input': {'command': 'php artisan test'}}),
        {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't1', 'content': 'boom', 'is_error': True}]}},
        assistant('msg_2', USAGE_2, {'type': 'tool_use', 'id': 't2', 'name': 'Edit', 'input': {'file_path': '/proj/routes.php'}}),
        {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 't2', 'content': 'ok'}]}},
    ]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for line in lines:
            f.write(json.dumps(line) + '\n')
        f.write('this line is not JSON\n')


class Session(object):
    """One made-up session. Every method sends one hook event."""

    def __init__(self, base, session='11111111-2222-3333-4444-555555555555', cwd='/proj'):
        self.base = base
        self.session = session
        self.cwd = cwd
        self.transcript = os.path.join(base, 'transcripts', session + '.jsonl')
        self.prompt_id = None

    def event(self, name, **payload):
        data = {'session_id': self.session, 'cwd': self.cwd, 'transcript_path': self.transcript, 'hook_event_name': name,
                'prompt_id': self.prompt_id, 'model': 'claude-opus-5-6', 'effort': {'level': 'medium'}}
        data.update(payload)
        done = subprocess.run([sys.executable, '-I', HOOK, name], input=json.dumps(data, ensure_ascii=False).encode('utf-8'),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(WORKLOG_DIR=self.base))
        assert done.returncode == 0, done.stderr
        assert done.stdout == b'' and done.stderr == b'', (done.stdout, done.stderr)

    def prompt(self, text, prompt_id='p1', notification=False):
        if not notification:
            self.prompt_id = prompt_id
        self.event('UserPromptSubmit', prompt=text, prompt_id=prompt_id)

    def edit(self, path, agent_id=None, agent_type=None, tool='Edit', **tool_input):
        tool_input.setdefault('file_path', path)
        extra = {'agent_id': agent_id, 'agent_type': agent_type} if agent_id else {}
        self.event('PostToolUse', tool_name=tool, tool_input=tool_input, tool_response={}, **extra)

    def agent_transcript(self, agent_id):
        return os.path.join(os.path.splitext(self.transcript)[0], 'subagents', 'agent-%s.jsonl' % agent_id)

    def agent_stop(self, agent_id, agent_type, model='claude-haiku-5-5', effort='medium', report='worker report', transcript=True):
        path = self.agent_transcript(agent_id)
        if transcript:
            write_agent_transcript(path, model)
        self.event('SubagentStop', agent_id=agent_id, agent_type=agent_type, model=model, effort={'level': effort},
                   agent_transcript_path=path, last_assistant_message=report)

    def agent(self, agent_id, agent_type, brief='the brief', report='worker report', model='claude-haiku-5-5', status='completed',
              description='a short label', by=None, asked_model=None, **tool_input):
        tool_input.update(subagent_type=agent_type, prompt=brief, description=description)
        if asked_model:
            tool_input['model'] = asked_model
        response = {'status': status, 'agentId': agent_id, 'resolvedModel': model}
        if status == 'async_launched':      # the shape Claude Code 2.1.358 really sends for a worker it runs in the background
            response.update(isAsync=True, description=description, prompt=brief, outputFile='/tmp/out', canReadOutputFile=True,
                            canContinueAgent=True)
        if status == 'completed':
            response.update(content=[{'type': 'text', 'text': report}], totalDurationMs=42000, totalToolUseCount=7,
                            usage={'input_tokens': 1, 'output_tokens': 2})
        extra = {'agent_id': by[0], 'agent_type': by[1]} if by else {}
        self.event('PostToolUse', tool_name='Agent', tool_input=tool_input, tool_response=response, tool_use_id='toolu_' + agent_id, **extra)

    def agent_failure(self, agent_type, error='the agent could not start'):
        self.event('PostToolUseFailure', tool_name='Agent', tool_input={'subagent_type': agent_type, 'prompt': 'the brief'},
                   error=error, tool_use_id='toolu_failed1')

    def stop(self, final):
        self.event('Stop', last_assistant_message=final)

    def end(self):
        self.event('SessionEnd', reason='other')

    def log(self):
        return read_jsonl(os.path.join(self.base, 'log'))

    def records(self, kind):
        return [r for r in self.log() if r.get('type') == kind]
