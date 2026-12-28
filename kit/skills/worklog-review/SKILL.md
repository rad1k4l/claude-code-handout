---
name: worklog-review
description: >-
  Review the delegation log and correct the experience file WORKERS.md from
  facts. Use when asked to review how work is handed to subagents, to check or
  fix the workers' experience, or on "/worklog-review", "разбери журнал
  воркеров", "поправь опыт воркеров", "проверь WORKERS.md". Best run on Fable
  or Opus.
---

# Review of the delegation log

Goal: WORKERS.md says only what the log supports. Facts first, edits second.

Everything is in one folder, `{{WORKLOG_DIR}}`:

- the experience file: `{{WORKLOG_DIR}}/WORKERS.md`
- the log: `{{WORKLOG_DIR}}/log/*.jsonl`
- the summary script: `{{WORKLOG_DIR}}/worklog_stats.py`, run it with this Python: `{{PYTHON}}`

Below, `stats` stands for that Python with that script, for example `stats --since 2026-12-01`.

## 1. Collect

- Read the last line of WORKERS.md (`Last review: <date> ...`). Run `stats --since <that date>`; without a date it
  reads the whole log.
- With fewer than about 20 hand-outs since the last review, say so and ask whether to go on: patterns will be weak.

## 2. Read the suspects

- For every suspect run `stats show <id>` and read the task, the brief, the report and how the turn ended.
- When that is not enough and the transcript still exists (its paths are in the record; transcripts are deleted after
  about 30 days), read the part of it after the hand-out.
- Also read 5 to 10 hand-outs that the master accepted, picked across workers: an accepted result can still be wrong.
  For code, look at the files the worker changed.

## 3. Name the cause of each one

a) weak spot of the worker: it did what it was asked, badly;
b) bad brief: no exact files, nothing about what must stay, no check named, two tasks in one;
c) wrong routing: this kind of work belongs to another worker or to the master itself;
d) the user's task was unclear;
e) not a failure: the master only polished the result.

Write a table: id, worker, kind of work, cause, one line of evidence.

## 4. Find patterns

- A pattern is the same cause with the same worker or the same kind of work, two or more times.
- One case counts alone only when it broke sign-in, data or money, or was reported as done when it was not.
- Compare with WORKERS.md: which lines the log confirms, which it contradicts, what is new.

## 5. Edit WORKERS.md

- Weak spot: one line under the worker: what goes wrong, how often (n of m), since when, how to guard against it.
- Routing: change a row of "Who gets what" when a worker failed a kind of work in more than a third of five or more
  cases, or when a cheaper worker did five or more of them clean.
- Briefing: add to "Briefing and checking" what the bad briefs had in common.
- Delete a line when ten or more later hand-outs of that kind show no such case. Lines about sign-in, data or money
  are deleted only on the user's word.
- Every line carries numbers or a date. Keep the file under 80 lines: merge and shorten before adding.
- End the file with `Last review: <today>, hand-outs <first id> to <last id>`.

## 6. Check the money

List with ids: Haiku hand-outs whose context went over 100K tokens; workers that ran on the master's own model;
workers above effort medium; hand-outs that were cheaper to do in the main session (a few tool calls); requests with
more than six hand-outs.

## 7. Report

In the user's language: the table of workers (hand-outs, accepted, fixed, redone, rejected, median price), the
patterns with ids, every edit of WORKERS.md with its reason, the money list, and what could not be decided.

Change only WORKERS.md. Changes of settings, agent files and rules are proposed in the report, not made.
