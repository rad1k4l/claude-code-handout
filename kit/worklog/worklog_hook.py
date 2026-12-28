#!/usr/bin/env python3
# worklog_hook.py <event>: a command hook of Claude Code. It keeps a full log of the work a session hands to
# subagents, so that the experience file (WORKERS.md) can later be checked against facts.
#
# Claude Code itself calls it (settings.json, block "hooks"), not the model, so nothing is skipped and no tokens are
# spent. The hook payload arrives on stdin as JSON.
#
# Where it writes: the folder this file is in (the variable WORKLOG_DIR overrides it, for tests):
#   log/<year>-<month>.jsonl   the log, one JSON object per line
#   state/<session>.events     scratch notes of a running session, removed when the session ends
#   debug/<date>.jsonl         raw payloads, only when the variable WORKLOG_DEBUG is set
# Settings: config.json in the same folder (prices for the cost estimate, "log_text").
#
# Records (field "type"):
#   handout         one piece of work given to a subagent: who gave it and on which model and effort, to which agent
#                   and model, the full brief, the full report, seconds, tokens, estimated price, number of requests,
#                   the largest context, tool counts, files the worker changed, shell commands it ran, tool errors it
#                   met. The first hand-out of a user request also carries the request itself ("task").
#   handout_failed  a hand-out that ended with an error of the tool
#   handout_done    the report of a worker that ran in the background (its "handout" line has no report yet)
#   followup        a message sent to a worker after its report (a sign of rework)
#   turn_end        how a turn that had hand-outs ended: the final answer of the master and how many edits the master
#                   made itself after the first hand-out (a sign that it redid the work)
#   experience      every change of a file named WORKERS.md: who changed it and what exactly
#
# The hook never stops or slows the session on purpose: every error is swallowed, nothing is printed, the exit code
# is always 0.
import json
import os
import re
import sys
import time

EVENT = sys.argv[1] if len(sys.argv) > 1 else ''
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('WORKLOG_DIR') or HERE
LOG_DIR = os.path.join(BASE, 'log')
STATE_DIR = os.path.join(BASE, 'state')

EDIT_TOOLS = ('Edit', 'Write', 'NotebookEdit', 'MultiEdit')
EXPERIENCE_FILE = 'workers.md'     # a change of a file with this name is logged as "experience"
# the return of a background worker also arrives as a "prompt": it continues the same request of the user
AUTO_PROMPTS = ('<task-notification', '<system-reminder', '[SYSTEM NOTIFICATION')
TEXT_FIELDS = ('task', 'brief', 'report', 'description', 'shell', 'error', 'removed', 'added', 'input')
STALE_STATE_DAYS = 14

# The same values as in config.json: they are used when that file is missing or broken.
DEFAULT_CONFIG = {
    'prices_usd_per_million_tokens': {
        'claude-fable-5-2': {'input': 8.0, 'cache_read': 0.20, 'output': 40.0},
        'claude-mythos-5-2': {'input': 8.0, 'cache_read': 0.20, 'output': 40.0},
        'claude-opus-5-6': {'input': 4.0, 'cache_read': 0.20, 'output': 20.0},
        'claude-opus-5-5': {'input': 4.0, 'cache_read': 0.20, 'output': 20.0},
        'claude-sonnet-5-6': {'input': 2.0, 'cache_read': 0.10, 'output': 10.0},
        'claude-sonnet-5-5': {'input': 2.0, 'cache_read': 0.10, 'output': 10.0},
        'claude-haiku-5-5': {'input': 0.10, 'cache_read': 0.01, 'output': 0.50,
                             'long_context_over': 100000, 'long_context_multiplier': 5},
    },
    'cache_write_multiplier': {'5m': 1.25, '1h': 2.0},
    'log_text': True,
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(os.path.join(BASE, 'config.json'), encoding='utf-8-sig') as f:
            user = json.load(f)
    except Exception:
        return cfg
    if isinstance(user, dict):
        if isinstance(user.get('prices_usd_per_million_tokens'), dict):
            cfg['prices_usd_per_million_tokens'] = user['prices_usd_per_million_tokens']
        if isinstance(user.get('cache_write_multiplier'), dict):
            cfg['cache_write_multiplier'].update(user['cache_write_multiplier'])
        if isinstance(user.get('log_text'), bool):
            cfg['log_text'] = user['log_text']
    return cfg


CONFIG = load_config()


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def append_line(path, obj):
    """One JSON object as one line, written with a single call so that parallel hooks do not mix their lines."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = memoryview((json.dumps(obj, ensure_ascii=False) + '\n').encode('utf-8', 'replace'))
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        while data:
            data = data[os.write(fd, data):]
    finally:
        os.close(fd)


def verdict_part(text):
    """The line "Hand-outs: ..." of a final answer: what stays of it when "log_text" is off."""
    start = text.lower().rfind('hand-outs:')
    if start < 0:
        return ''
    part = text[start:start + 1000]
    end = part.find('\n\n')
    return part if end < 0 else part[:end]


def without_text(record):
    """The record with every text replaced by its length (the setting "log_text": false)."""
    out = dict(record)
    for key in TEXT_FIELDS:
        value = out.get(key)
        if value in (None, '', [], {}):
            continue
        out[key + '_chars'] = len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))
        del out[key]
    if out.get('final'):
        out['final'] = verdict_part(out['final'])
    return out


def log(record):
    if not CONFIG['log_text']:
        record = without_text(record)
    append_line(os.path.join(LOG_DIR, time.strftime('%Y-%m') + '.jsonl'), record)


def state_path(session):
    return os.path.join(STATE_DIR, re.sub(r'[^A-Za-z0-9_.-]', '_', session) + '.events')


def events(session):
    out = []
    try:
        with open(state_path(session), encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def note(session, obj):
    append_line(state_path(session), obj)


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(x.get('text', '') for x in content if isinstance(x, dict) and x.get('type') == 'text')
    return '' if content is None else json.dumps(content, ensure_ascii=False)


def effort_of(payload):
    effort = payload.get('effort')
    if isinstance(effort, dict):
        return effort.get('level')
    return effort if isinstance(effort, str) else None


def model_of(payload):
    model = payload.get('model')
    if isinstance(model, dict):
        return model.get('id') or model.get('name') or model.get('display_name')
    return model


def actor(payload):
    """"master" for the main conversation, the agent type for a subagent."""
    if payload.get('agent_id'):
        return payload.get('agent_type') or 'subagent'
    return 'master'


def price_entry(model):
    name = str(model or '').lower()
    for key, entry in CONFIG['prices_usd_per_million_tokens'].items():
        if isinstance(entry, dict) and str(key).lower() in name:
            return entry
    return None


def request_cost(model, inp, write_5m, write_1h, cache_read, out):
    """Estimated price of one API request in USD, or None when the model has no price in config.json."""
    p = price_entry(model)
    if not p:
        return None
    try:
        over = p.get('long_context_over')
        mult = p.get('long_context_multiplier', 1) if over and inp + write_5m + write_1h + cache_read > over else 1
        w = CONFIG['cache_write_multiplier']
        tokens_at_input_price = inp + write_5m * w['5m'] + write_1h * w['1h']
        return mult * (tokens_at_input_price * p['input'] + cache_read * p['cache_read'] + out * p['output']) / 1e6
    except Exception:
        return None


def read_agent_transcript(path):
    """Requests, tokens, price, largest context, shell commands and tool errors of one worker, from its transcript."""
    requests = {}     # API message id -> (model, input, cache write 5 min, cache write 1 hour, cache read, output)
    shell = []
    tools = {}
    errors = 0
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            m = d.get('message') if isinstance(d, dict) else None
            if not isinstance(m, dict):
                continue
            content = m.get('content')
            if d.get('type') == 'assistant' and m.get('id'):
                u = m.get('usage') or {}
                written = u.get('cache_creation_input_tokens') or 0
                detail = u.get('cache_creation')
                if isinstance(detail, dict):
                    write_5m = detail.get('ephemeral_5m_input_tokens') or 0
                    write_1h = max(detail.get('ephemeral_1h_input_tokens') or 0, written - write_5m)
                else:       # no breakdown: count every written token at the dearer, one hour price
                    write_5m, write_1h = 0, written
                # one API answer is stored as several lines with the same id: the last line has the final usage
                requests[m['id']] = (m.get('model'), u.get('input_tokens') or 0, write_5m, write_1h,
                                     u.get('cache_read_input_tokens') or 0, u.get('output_tokens') or 0)
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get('type') == 'tool_use':
                        tools[block.get('name')] = tools.get(block.get('name'), 0) + 1
                        if block.get('name') in ('Bash', 'PowerShell') and len(shell) < 40:
                            shell.append(str((block.get('input') or {}).get('command', ''))[:200])
            elif d.get('type') == 'user' and isinstance(content, list):
                errors += sum(1 for block in content
                              if isinstance(block, dict) and block.get('type') == 'tool_result' and block.get('is_error'))
    rows = list(requests.values())
    costs = [request_cost(*row) for row in rows]
    return {
        'requests': len(rows),
        'max_context': max((r[1] + r[2] + r[3] + r[4] for r in rows), default=0),
        'tokens': {'in': sum(r[1] for r in rows), 'cache_write': sum(r[2] + r[3] for r in rows),
                   'cache_read': sum(r[4] for r in rows), 'out': sum(r[5] for r in rows)},
        'cost_est_usd': round(sum(costs), 4) if rows and None not in costs else None,
        'tool_calls': tools,
        'shell': shell,
        'tool_errors': errors,
    }


def files_changed_by(evs, agent_id):
    return sorted({e.get('path') for e in evs if e.get('e') == 'edit' and e.get('agent_id') == agent_id and e.get('path')})


def last_prompt_index(evs):
    return max((i for i, e in enumerate(evs) if e.get('e') == 'prompt'), default=-1)


def on_user_prompt(payload, session):
    text = str(payload.get('prompt') or '')
    auto = text.lstrip()[:40].startswith(AUTO_PROMPTS)
    note(session, {'e': 'notification' if auto else 'prompt', 'prompt_id': payload.get('prompt_id'), 'ts': now(),
                   'text': text[:6000] if CONFIG['log_text'] else ''})


def on_subagent_stop(payload, session):
    agent_id = payload.get('agent_id')
    note(session, {'e': 'substop', 'agent_id': agent_id, 'effort': effort_of(payload), 'model': model_of(payload),
                   'transcript': payload.get('agent_transcript_path')})
    if not agent_id:
        return
    # a worker that ran in the background: its hand-out was logged at the start without a report, the report comes now
    evs = events(session)
    start = next((e for e in evs if e.get('e') == 'handout' and e.get('agent_id') == agent_id and e.get('background')), None)
    if not start:
        return
    record = {'type': 'handout_done', 'ts': now(), 'id': start.get('id'), 'session': session, 'project': payload.get('cwd'),
              'agent': payload.get('agent_type'), 'model': model_of(payload), 'effort': effort_of(payload),
              'report': str(payload.get('last_assistant_message') or ''), 'agent_id': agent_id,
              'agent_transcript': payload.get('agent_transcript_path'), 'files_changed': files_changed_by(evs, agent_id)}
    if start.get('t'):
        record['seconds'] = round(time.time() - start['t'], 1)
    try:
        record.update(read_agent_transcript(payload.get('agent_transcript_path')))
    except Exception:
        pass
    log(record)


def on_edit(payload, session, tool, tool_input):
    path = tool_input.get('file_path') or tool_input.get('notebook_path') or ''
    note(session, {'e': 'edit', 'agent_id': payload.get('agent_id'), 'path': path})
    if os.path.basename(path).lower() == EXPERIENCE_FILE:
        log({'type': 'experience', 'ts': now(), 'session': session, 'project': payload.get('cwd'), 'by': actor(payload),
             'model': model_of(payload), 'file': path, 'tool': tool,
             'removed': str(tool_input.get('old_string') or '')[:20000],
             'added': str(tool_input.get('new_string') or tool_input.get('content') or '')[:20000]})


def on_send_message(payload, session, tool_input):
    prompts = [e for e in events(session) if e.get('e') == 'prompt']
    as_text = json.dumps(tool_input, ensure_ascii=False)
    log({'type': 'followup', 'ts': now(), 'session': session,
         'request_id': (prompts[-1].get('prompt_id') if prompts else None) or payload.get('prompt_id'),
         'project': payload.get('cwd'), 'by': actor(payload),
         'input': tool_input if len(as_text) <= 20000 else {'cut': as_text[:20000]}})


def on_agent(payload, session, tool_input, failed):
    evs = events(session)
    response = payload.get('tool_response') if isinstance(payload.get('tool_response'), dict) else {}
    agent_id = response.get('agentId')
    k = last_prompt_index(evs)
    current = evs[k] if k >= 0 else {}
    earlier = sum(1 for e in evs[k + 1:] if e.get('e') == 'handout')
    stop = next((e for e in reversed(evs) if e.get('e') == 'substop' and e.get('agent_id') == agent_id), {}) if agent_id else {}
    # Claude Code may start a worker in the background by itself: the answer then says so, the input does not
    background = bool(tool_input.get('run_in_background')) or response.get('isAsync') is True or response.get('status') == 'async_launched'
    record = {
        'type': 'handout_failed' if failed else 'handout', 'ts': now(),
        'id': time.strftime('%y%m%d-%H%M%S') + '-' + str(agent_id or payload.get('tool_use_id') or '')[-6:],
        'session': session, 'request_id': current.get('prompt_id') or payload.get('prompt_id'),
        'n_in_request': earlier + 1, 'project': payload.get('cwd'),
        'by': actor(payload), 'by_model': model_of(payload), 'by_effort': effort_of(payload),
        'agent': tool_input.get('subagent_type') or response.get('agentType'), 'asked_model': tool_input.get('model'),
        'model': response.get('resolvedModel') or stop.get('model'), 'effort': stop.get('effort'),
        'background': background, 'description': tool_input.get('description'), 'brief': tool_input.get('prompt'),
        'status': response.get('status') or ('failed' if failed else None),
        'report': text_of(response.get('content')),
        'seconds': round((response.get('totalDurationMs') or payload.get('duration_ms') or 0) / 1000, 1),
        'tool_uses': response.get('totalToolUseCount'), 'tool_stats': response.get('toolStats'),
        'agent_id': agent_id, 'transcript': payload.get('transcript_path'),
    }
    if failed:
        record['error'] = str(payload.get('error') or payload.get('tool_error') or payload.get('tool_response') or '')[:4000]
    if earlier == 0 and current.get('text'):
        record['task'] = current['text']
    record['files_changed'] = files_changed_by(evs, agent_id) if agent_id else []
    transcript = stop.get('transcript')
    if not transcript and agent_id and payload.get('transcript_path'):
        transcript = os.path.join(os.path.splitext(payload['transcript_path'])[0], 'subagents', 'agent-%s.jsonl' % agent_id)
    record['agent_transcript'] = transcript
    try:
        if stop or not background:      # a worker still running in the background has no full transcript yet
            record.update(read_agent_transcript(transcript))
    except Exception:
        u = response.get('usage') or {}
        record['tokens'] = {'in': u.get('input_tokens'), 'cache_write': u.get('cache_creation_input_tokens'),
                            'cache_read': u.get('cache_read_input_tokens'), 'out': u.get('output_tokens'),
                            'total': response.get('totalTokens')}
    log(record)
    note(session, {'e': 'handout', 'prompt_id': payload.get('prompt_id'), 'agent_id': agent_id, 'id': record['id'],
                   'background': background, 't': time.time()})


def on_stop(payload, session):
    evs = events(session)
    k = last_prompt_index(evs)
    tail = evs[k + 1:]
    first = next((i for i, e in enumerate(tail) if e.get('e') == 'handout'), None)
    if first is None:
        return
    # a turn can stop more than once (it waits for a background worker and goes on): the last turn_end of a request counts
    own = [e.get('path') for e in tail[first + 1:]
           if e.get('e') == 'edit' and not e.get('agent_id') and os.path.basename(e.get('path') or '').lower() != EXPERIENCE_FILE]
    log({'type': 'turn_end', 'ts': now(), 'n': 1 + sum(1 for e in tail if e.get('e') == 'turn_end'), 'session': session,
         'request_id': (evs[k].get('prompt_id') if k >= 0 else None) or payload.get('prompt_id'),
         'project': payload.get('cwd'), 'model': model_of(payload), 'effort': effort_of(payload),
         'handouts': [e.get('id') for e in tail if e.get('e') == 'handout'],
         'master_edits_after_handout': len(own), 'master_files': sorted({p for p in own if p}),
         'final': str(payload.get('last_assistant_message') or '')[:6000]})
    note(session, {'e': 'turn_end'})


def on_session_end(session):
    try:
        os.remove(state_path(session))
    except Exception:
        pass
    limit = time.time() - STALE_STATE_DAYS * 86400     # notes of sessions that ended without this event
    try:
        for name in os.listdir(STATE_DIR):
            path = os.path.join(STATE_DIR, name)
            if name.endswith('.events') and os.path.getmtime(path) < limit:
                os.remove(path)
    except Exception:
        pass


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace'))
    except Exception:
        return
    if not isinstance(payload, dict):
        return
    if os.environ.get('WORKLOG_DEBUG'):     # keeps the raw payloads, to see what a new version of Claude Code sends
        append_line(os.path.join(BASE, 'debug', time.strftime('%Y-%m-%d') + '.jsonl'), {'event': EVENT, 'payload': payload})
    session = str(payload.get('session_id') or 'nosession')
    tool = payload.get('tool_name')
    tool_input = payload.get('tool_input') if isinstance(payload.get('tool_input'), dict) else {}

    if EVENT == 'UserPromptSubmit':
        on_user_prompt(payload, session)
    elif EVENT == 'SubagentStop':
        on_subagent_stop(payload, session)
    elif EVENT == 'PostToolUse' and tool in EDIT_TOOLS:
        on_edit(payload, session, tool, tool_input)
    elif EVENT == 'PostToolUse' and tool == 'SendMessage':
        on_send_message(payload, session, tool_input)
    elif EVENT in ('PostToolUse', 'PostToolUseFailure') and tool == 'Agent':
        on_agent(payload, session, tool_input, failed=EVENT == 'PostToolUseFailure')
    elif EVENT == 'Stop':
        on_stop(payload, session)
    elif EVENT == 'SessionEnd':
        on_session_end(session)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        pass
