#!/usr/bin/env python3
# worklog_stats.py [--since YYYY-MM-DD] [--project TEXT] [--dir FOLDER]   summary of the delegation log
# worklog_stats.py show <id> [--dir FOLDER]                               one hand-out in full: task, brief, report, verdict
#
# Reads log/*.jsonl written by worklog_hook.py. The folder is --dir, or the variable WORKLOG_DIR, or the folder this
# file is in. Prints: workers with their verdicts and prices, the hand-outs worth reading ("suspects"), the most
# expensive hand-outs, and the changes of the experience file. Verdicts come from the line "Hand-outs: ..." that the
# master writes at the end of a turn; the script also marks a hand-out when the master edited the same files after
# the worker, whatever the master said.
import argparse
import collections
import glob
import io
import json
import os
import re
import statistics
import sys

VERDICT = re.compile(r'([\w.-]+(?::[\w.-]+)*)[`*_"\']*\s*:\s*[`*_"\']*(accepted|fixed by me|redone|rejected)[`*_"\']*(?:\s*\(([^)]*)\))?', re.I)
BAD_VERDICTS = ('fixed by me', 'redone', 'rejected')
SHOW_FIELDS = ('id', 'ts', 'project', 'by', 'by_model', 'by_effort', 'agent', 'model', 'effort', 'status', 'seconds',
               'requests', 'max_context', 'tokens', 'cost_est_usd', 'tool_calls', 'tool_errors', 'files_changed', 'shell',
               'verdict', 'why', 'same_files', 'followups', 'transcript', 'agent_transcript')
SHOW_TEXTS = (('task', 'TASK OF THE USER'), ('brief', 'BRIEF'), ('report', 'REPORT OF THE WORKER'), ('error', 'ERROR'),
              ('final', 'HOW THE TURN ENDED'))


def parse_args(argv):
    p = argparse.ArgumentParser(prog='worklog_stats.py', description='Summary of the delegation log, or one hand-out in full.')
    p.add_argument('command', nargs='?', choices=['show'], help='"show <id>" prints one hand-out in full')
    p.add_argument('id', nargs='?', help='id of the hand-out for "show"')
    p.add_argument('--since', default='', help='only hand-outs from this date on, YYYY-MM-DD')
    p.add_argument('--project', default='', help='only hand-outs whose project folder contains this text')
    p.add_argument('--dir', help='folder of the log (the one that holds log/); by default the folder of this script')
    return p.parse_args(argv)


def load(base):
    records = []
    for path in sorted(glob.glob(os.path.join(base, 'log', '*.jsonl'))):
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    record = json.loads(line)
                except Exception:
                    continue
                if isinstance(record, dict):
                    records.append(record)
    return records


def build(records):
    """Hand-outs by id, each with the verdict of the master, and the changes of the experience file."""
    hand = {}
    ends = {}
    follow = collections.Counter()
    experience = []
    for r in records:
        kind = r.get('type')
        if kind in ('handout', 'handout_failed'):
            hand[r.get('id')] = dict(r)
        elif kind == 'handout_done' and r.get('id') in hand:
            hand[r['id']].update({k: v for k, v in r.items() if k not in ('type', 'ts', 'id') and v not in (None, '', [], {})})
            hand[r['id']]['status'] = 'completed'
        elif kind == 'turn_end':
            ends[(r.get('session'), r.get('request_id'))] = r      # the last one of a request wins
        elif kind == 'followup':
            follow[(r.get('session'), r.get('request_id'))] += 1
        elif kind == 'experience':
            experience.append(r)
    by_request = collections.defaultdict(list)
    for h in hand.values():
        by_request[(h.get('session'), h.get('request_id'))].append(h)
    for key, items in by_request.items():
        end = ends.get(key) or {}
        final = end.get('final') or ''
        said = collections.defaultdict(list)
        label = final.lower().rfind('hand-outs:')
        if label >= 0:
            for m in VERDICT.finditer(final[label + len('hand-outs:'):]):
                said[m.group(1).lower()].append((m.group(2).lower(), m.group(3) or ''))
        master_files = {os.path.normcase(x) for x in end.get('master_files') or []}
        task = next((h['task'] for h in items if h.get('task')), None)     # the log keeps it with the first hand-out only
        # verdicts go to the hand-outs of an agent in the order they were made; one that never started comes last
        for h in sorted(items, key=lambda x: (x.get('type') == 'handout_failed', x.get('ts', ''))):
            queue = said.get(str(h.get('agent')).lower()) or []
            h['verdict'], h['why'] = queue.pop(0) if queue else ('', '')
            h['same_files'] = sorted(os.path.basename(x) for x in (h.get('files_changed') or []) if os.path.normcase(x) in master_files)
            h['followups'] = follow.get(key, 0)
            h['final'] = final
            if task:
                h['task'] = task
    return hand, experience


def short(model):
    return re.sub(r'^claude-', '', str(model or '?'))


def not_finished(h):
    return h.get('type') == 'handout_failed' or h.get('status') not in ('completed', None)


def show(h):
    for key in SHOW_FIELDS:
        if h.get(key) not in (None, '', [], {}):
            print('%-16s %s' % (key, h[key]))
    for key, title in SHOW_TEXTS:
        if h.get(key):
            print('\n===== %s\n%s' % (title, h[key]))


def summary(items, experience, since):
    print('Hand-outs: %d, from %s to %s, in %d requests of the user. Estimated price of the workers: $%.2f' % (
        len(items), min(h['ts'] for h in items)[:10], max(h['ts'] for h in items)[:10],
        len({(h.get('session'), h.get('request_id')) for h in items}), sum(h.get('cost_est_usd') or 0 for h in items)))

    print('\nWORKERS (agent, model, effort)')
    print('%-42s %5s %5s %5s %5s %5s %5s %6s %6s %8s %8s %6s' % ('', 'n', 'ok', 'fixed', 'redo', 'rej', '?', 'same', 'failed', 'med s', 'med $', '>100K'))
    groups = collections.defaultdict(list)
    for h in items:
        groups[(str(h.get('agent')), short(h.get('model')), str(h.get('effort') or '?'))].append(h)
    for key, group in sorted(groups.items(), key=lambda x: -len(x[1])):
        verdicts = collections.Counter(h['verdict'] for h in group)
        costs = [h['cost_est_usd'] for h in group if h.get('cost_est_usd') is not None]
        print('%-42s %5d %5d %5d %5d %5d %5d %6d %6d %8.0f %8.3f %6d' % (
            ' / '.join(key)[:42], len(group), verdicts['accepted'], verdicts['fixed by me'], verdicts['redone'], verdicts['rejected'],
            verdicts[''], sum(1 for h in group if h['same_files']), sum(1 for h in group if not_finished(h)),
            statistics.median(h.get('seconds') or 0 for h in group), statistics.median(costs) if costs else 0,
            sum(1 for h in group if (h.get('max_context') or 0) > 100000)))
    print('  ok/fixed/redo/rej = what the master said in its "Hand-outs:" line, ? = it said nothing; same = the master then edited files the worker had changed;')
    print('  >100K = hand-outs whose context went over 100K tokens (Haiku costs 5 times more there).')

    print('\nMASTERS (model, effort): hand-outs')
    masters = collections.Counter((short(h.get('by_model')), str(h.get('by_effort') or '?'), str(h.get('by'))) for h in items)
    for key, n in masters.most_common():
        print('  %-40s %d' % (' / '.join(key), n))

    suspects = [h for h in items if h['verdict'] in BAD_VERDICTS or h['same_files'] or not_finished(h) or (h.get('tool_errors') or 0) >= 5]
    print('\nSUSPECTS: %d (read each with: worklog_stats.py show <id>)' % len(suspects))
    for h in sorted(suspects, key=lambda x: x['ts']):
        why = [h['verdict'] + (' (%s)' % h['why'] if h['why'] else '')] if h['verdict'] in BAD_VERDICTS else []
        if h['same_files']:
            why.append('master edited ' + ', '.join(h['same_files'][:3]))
        if not_finished(h):
            why.append('status ' + str(h.get('status')))
        if (h.get('tool_errors') or 0) >= 5:
            why.append('%d tool errors' % h['tool_errors'])
        print('  %s  %-22s %-44s %s' % (h['id'], (str(h.get('agent')) + '/' + short(h.get('model')))[:22], str(h.get('description') or '')[:44], '; '.join(why)))

    print('\nMOST EXPENSIVE')
    for h in sorted(items, key=lambda x: -(x.get('cost_est_usd') or 0))[:5]:
        print('  %s  $%-7.3f %5.0f s  %-22s %s' % (h['id'], h.get('cost_est_usd') or 0, h.get('seconds') or 0,
                                               (str(h.get('agent')) + '/' + short(h.get('model')))[:22], str(h.get('description') or '')[:50]))

    changes = [e for e in experience if e.get('ts', '') >= since]
    print('\nCHANGES OF THE EXPERIENCE FILE: %d' % len(changes))
    for e in changes[-15:]:
        added = ' / '.join(x.strip() for x in str(e.get('added') or '').strip().splitlines()[-2:])[:110]
        print('  %s  by %-8s %s' % (e.get('ts', '')[:16], e.get('by'), added))


def main(argv):
    args = parse_args(argv)
    base = args.dir or os.environ.get('WORKLOG_DIR') or os.path.dirname(os.path.abspath(__file__))
    hand, experience = build(load(base))
    if args.command == 'show':
        h = hand.get(args.id)
        if not h:
            sys.exit('no hand-out with this id')
        show(h)
        return
    project = args.project.lower()
    items = [h for h in hand.values() if h.get('ts', '') >= args.since and project in str(h.get('project') or '').lower()]
    if not items:
        sys.exit('no hand-outs in %s for this filter' % os.path.join(base, 'log'))
    summary(items, experience, args.since)


if __name__ == '__main__':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    main(sys.argv[1:])
