# claude-code-handout

[Русская версия](README.ru.md)

A delegation scheme for Claude Code. The expensive model plans, hands work out and checks it. Cheap models do the work. A log written by hooks keeps every hand-out, and a review turns the log into an experience file that the master reads.

```
                               YOU
                                │ task
                                ▼
        ┌───────────────────────────────────────────────────┐
        │ MASTER: Opus 5.6 (or Fable 5.2), effort medium    │       WORKERS.md
        │ plans, hands out, checks; small things itself     │ ◄───► experience: who gets which work,
        └─────┬────────────┬────────────┬────────────┬──────┘       who gets what wrong
              │            │            │            │                      ▲
              ▼            ▼            ▼            ▼                      │
          Explore        step        worker       browser                   │
          Haiku          Haiku       Sonnet       Haiku                     │
          medium         medium      medium       medium                    │
          search,        a step of   a step       pages                     │
          reading,       a written   that needs   in Chrome                 │
          tests          plan        judgment                               │
              │            │            │            │                      │
              └────────────┴──────┬─────┴────────────┘                      │
                                  ▼                                         │
          report of up to 15 lines -> master: git diff, tests,              │
          ends the turn with "Hand-outs: who: accepted / fixed by me"       │
                                  │                                         │
   LOG: written by Claude Code    ▼  (hooks), the model takes no part       │
        ┌────────────────────────────────────────────────────┐              │
        │ worklog/log/2026-12.jsonl: one line per hand-out   │              │
        │ full brief and report, model, effort, time,        │              │
        │ tokens, price, files changed, master's verdict     │              │
        └────────────────────────────────────────────────────┘              │
                                  ▼                                         │
   REVIEW: once a month or after a bad week                                 │
        /worklog-review: summary -> reads the disputed hand-outs -> causes ─┘
        and edits WORKERS.md only for cases that repeat
```

## Why

Measured by the author on 27-28.12.2026, Claude Code 2.1.358, real tasks from four private web projects (PHP and Go). Samples are small, often one run per cell. Details and limits: [docs/EVIDENCE.md](docs/EVIDENCE.md).

| Finding | Numbers |
|---|---|
| A short plan by Opus at medium plus Haiku costs about half of Opus alone at xhigh | medium task $0.9-1.1 against $1.9-2.5; large task $2.1 against $4.6. Against Opus alone at medium ($1.5-1.7 on the medium tasks) the gap is about a third |
| Haiku cannot do a large task alone, and can by a plan | alone 0 of 8, by the master's short plan 6 of 6 |
| Raising Haiku's effort does not help | max costs 4.5-6 times more than medium, takes 3-6 times longer, no better result |
| Two levels, not three | master, Sonnet in the middle, Haiku below: 2.5-6 times the price, same result |
| Browser steps belong to an agent | a step from the main session $0.10-0.32, from the Haiku agent a fraction of a cent |

## What gets installed

Everything goes into one Claude Code configuration folder (`~/.claude`, or the one `CLAUDE_CONFIG_DIR` names).

| What | Where | What for |
|---|---|---|
| Four workers | `agents/Explore.md`, `step.md`, `worker.md`, `browser.md` | `Explore` replaces the built-in agent of that name |
| Rules of the master | a marked block at the end of `CLAUDE.md` | who gets which work, how to brief, how to check, the verdict line |
| Experience | `worklog/WORKERS.md` | routing table and weak spots of each worker; seeded with the author's measurements |
| Log | `worklog/worklog_hook.py`, hooks in `settings.json` | writes `worklog/log/<year>-<month>.jsonl` |
| Summary | `worklog/worklog_stats.py` | numbers per worker, hand-outs worth reading |
| Review | `skills/worklog-review/SKILL.md` | `/worklog-review` checks WORKERS.md against the log |
| Defaults for other subagents | `env` in `settings.json` | `CLAUDE_CODE_SUBAGENT_MODEL=sonnet`, `CLAUDE_CODE_SUBAGENT_EFFORT=medium`: a subagent without a model of its own no longer inherits the master's model and effort |
| One permission | `permissions.allow` in `settings.json` | lets a session read `worklog/WORKERS.md` without asking; read only, that one file |

It is an installer and not a plugin on purpose: a plugin cannot set `env`, cannot replace the built-in `Explore`, and its files cannot be edited in place.

## Install

Needs Python 3.8 or later and a recent Claude Code. The settings it uses are documented from version 2.1.315 on; it was tested only on 2.1.358.

```
git clone https://github.com/rad1k4l/claude-code-handout
cd claude-code-handout
python install.py --dry-run     # shows every change, makes none
python install.py               # shows the same list and asks before it changes anything
```

On macOS and Linux the command is `python3`. Then restart Claude Code.

- Another profile: `python install.py --config-dir /path/to/profile`.
- Files that were there before are kept. `settings.json` and `CLAUDE.md` are copied to `worklog/backups/` before they change.
- `--no-env` leaves the defaults for subagents alone.
- `python install.py --status` shows what is installed, what you changed and whether the hooks can still find Python.

## Use

Work as usual. The master hands work out by the rules and ends such a turn with a line like:

```
Hand-outs: Explore: accepted, step: fixed by me (the sign-in check was removed)
```

The log needs no attention. To see the numbers:

```
python ~/.claude/worklog/worklog_stats.py --since 2026-12-01
python ~/.claude/worklog/worklog_stats.py show <id>
```

After a week or two, or after a bad week, run `/worklog-review` in a session on Opus or Fable. It reads the summary and every disputed hand-out, names the cause, and edits WORKERS.md only for cases that repeat.

**WORKERS.md lives in the configuration folder, outside your projects.** Reading it is allowed by the installed permission. Changing it is not: Claude Code asks you each time the master or the review wants to edit it, and refuses where nobody can answer (a headless run). You see every change of the experience, which is the point, but it is a click.

## Tune it to your work

The installed files are yours. A reinstall never overwrites a file you changed: it keeps yours and puts the new default into `worklog/defaults/`.

| To change | Edit |
|---|---|
| Model, effort, tools or instructions of a worker | `agents/<name>.md` |
| Who gets which work, weak spots | `worklog/WORKERS.md`, by hand or with `/worklog-review` |
| Rules of the master | the block between `handout:begin` and `handout:end` in `CLAUDE.md` |
| Prices for the cost estimate, other models | `worklog/config.json` |
| Keep numbers only, no prompts or code in the log | `"log_text": false` in `worklog/config.json` |
| Default model and effort of other subagents | `env` in `settings.json` |
| Effort of the master | `/effort medium` in a session. It sets most of the price of a chain |

The seed in WORKERS.md is the author's data, not yours. The loop that makes it yours: work, let the log fill, run the review, repeat. To compare two settings of a worker, change one, work for a while, and read the `WORKERS` table of the summary: it groups hand-outs by agent, model and effort.

## What the log holds

Full briefs and reports, so pieces of your code and your requests, in plain text in `worklog/log/`. It stays on your machine and is sent nowhere. Claude Code removes its own session transcripts after a retention period; this log stays until you delete it. Record format: [docs/LOG.md](docs/LOG.md).

## Uninstall

```
python install.py --uninstall
```

Removes the workers, the skill, the hooks, the permission, the rules block and the `env` values it added. Files you changed are kept. The log and WORKERS.md stay in `worklog/`: delete that folder yourself.

## What was checked, and what was not

Checked on 28.12.2026:

- 74 tests of the hook, the summary and the installer: Windows with Python 3.14 and 3.13, Linux with Python 3.9 and 3.8.
- The installed workers and skill pass `claude plugin validate --strict`.
- Real headless sessions on Claude Code 2.1.358 for Windows with a Haiku master and the kit installed in a project's `.claude` folder: the master read WORKERS.md, handed work to `step`, `Explore` and `worker`, wrote the verdict line; the log held each hand-out with its report, files, tokens and price, and the price of the Sonnet worker matched Claude Code's own figure.

Not checked:

- An install into a real user profile, and interactive sessions.
- A master on Opus or Fable. The trial masters were Haiku.
- macOS, and a real Claude Code session on Linux.
- A run of `/worklog-review`.
- A logged change of WORKERS.md in a real session: in the headless trials the edit was refused.

## License

MIT, see [LICENSE](LICENSE).
