# The delegation log

`worklog/log/<year>-<month>.jsonl` in the configuration folder, one JSON object per line. Written by `worklog_hook.py`, which Claude Code starts on its hook events. The model takes no part, so nothing is skipped and no tokens are spent.

## Records

Every record has `type`, `ts` (local time), `session` and `project` (the working folder).

| `type` | When | Main fields |
|---|---|---|
| `handout` | a piece of work was given to a subagent | see below |
| `handout_done` | a worker that ran in the background reported | `id` of its `handout`, `report`, `seconds`, `files_changed`, tokens and price |
| `handout_failed` | the Agent tool ended with an error | as `handout`, plus `error` |
| `followup` | a message was sent to a worker after its report | `request_id`, `by`, `input` |
| `turn_end` | a turn that had hand-outs ended | `handouts`, `final`, `master_edits_after_handout`, `master_files`, `n` |
| `experience` | a file named `WORKERS.md` was changed | `by`, `model`, `file`, `tool`, `removed`, `added` |

Claude Code may run a worker in the background by itself (2.1.358 did so for `step` and `worker` in the trial sessions). Such a hand-out is two lines: `handout` at the start (`status: async_launched`, no report) and `handout_done` at the end. The summary script joins them.

A turn can stop more than once while it waits for a background worker. Each stop writes a `turn_end`; the last one of a request counts (`n` is its number).

## Fields of a hand-out

| Field | Meaning |
|---|---|
| `id` | date, time and the last six characters of the agent id |
| `request_id`, `n_in_request` | the user's request it belongs to, and its number within it |
| `by`, `by_model`, `by_effort` | who handed it out: `master` or the type of a subagent, with model and effort |
| `agent`, `asked_model`, `model`, `effort` | to whom: agent type, the model named in the call, the model it ran on, its effort |
| `background`, `status` | whether it ran in the background; `completed`, `async_launched` or `failed` |
| `task` | the user's request, kept with the first hand-out of a request only |
| `description`, `brief`, `report` | the label, the full brief and the full report |
| `seconds`, `tool_uses` | time and number of tool calls |
| `requests`, `max_context`, `tokens` | API requests of the worker, its largest context, token sums (`in`, `cache_write`, `cache_read`, `out`) |
| `cost_est_usd` | estimated price, see below; absent when a model has no price |
| `tool_calls`, `shell`, `tool_errors` | tool counts, up to 40 shell commands, tool results marked as errors |
| `files_changed` | files the worker edited |
| `transcript`, `agent_transcript` | transcripts of the session and of the worker (Claude Code removes them after its retention period) |

## Verdicts

The master ends a turn with `Hand-outs: <agent>: accepted`, `fixed by me (what)`, `redone (why)` or `rejected (why)`. The summary takes the verdicts from the last such line of the last `turn_end` of the request and gives them to the hand-outs of each agent in the order they were made. It also marks a hand-out when the master edited the same files after the worker, whatever the master said.

## Price estimate

Counted from the worker's own transcript, per API request: input, cache writes, cache reads and output, at the list prices in `worklog/config.json`. Cache writes cost 1.25 times the input price for the five minute cache and 2 times for the one hour cache. A key in `prices_usd_per_million_tokens` is matched as a part of the model id, the first match wins; `long_context_over` and `long_context_multiplier` raise the price of a request above that many tokens. It is an estimate: it knows nothing of your plan or discounts.

## Settings and switches

- `"log_text": false` in `worklog/config.json`: texts (task, brief, report, label, commands, error, changes of the experience) are replaced by their length, and of the final answer only the `Hand-outs:` line is kept. Numbers, agent and model names and file paths stay. The review then has little to read.
- The variable `WORKLOG_DEBUG=1` keeps every raw hook payload in `worklog/debug/`. Use it when a new version of Claude Code seems to send something else.
- The variable `WORKLOG_DIR` moves log, state and settings to another folder. The tests use it.

## Reading it yourself

```
python worklog_stats.py                      # summary of the whole log
python worklog_stats.py --since 2026-12-01 --project shop
python worklog_stats.py show 261228-212659-9df393
```

The hook never stops a session: every error is swallowed and the exit code is always 0. If the log stays empty, run `python install.py --status`.
