# Workers: who gets which work, and what each one gets wrong

The master reads this file before the first hand-out of a session, so keep it short (under 80 lines).
The lines below are a seed: the kit author's measurements of 27-28.12.2026 on web projects in PHP and Go (Claude Code 2.1.358). They are not your data. `/worklog-review` checks them against your own log and replaces what the log does not support.
When a hand-out goes wrong in a new way, add one dated line under that worker. When a line stops being true, delete it.

## Who gets what

| Work | Give it to | Measured |
|---|---|---|
| Search in code, reading big files and logs, running tests and summarizing | `Explore` (Haiku, effort medium) | found 16 of 16 routes and 8 of 8 places; 15-65 s, under 3 cents |
| Reading web pages, collecting data in the browser | `browser` (Haiku, medium) | 13-35 s, under 1 cent a task; a browser step from the main session costs $0.10-0.32 |
| Browser steps that change data | `browser` with `model: sonnet` in the call | not measured |
| A step that needs judgment or has no plan behind it | `worker` (Sonnet, medium) | Sonnet: no defect in 24 attempts |
| Steps of a written plan | `step` (Haiku, medium) | by the master's plan 6 of 6, the large task included; 5-50 cents a task |
| A medium task as a whole, without a plan | `worker` (Sonnet, medium) | Haiku alone: 8 of 10, and see its weak spots |
| A large task (15+ files) | short plan by the master (at most 60 lines, no ready code), then `step` or `worker` carries it out | alone: Haiku 0 of 8; by the plan: 6 of 6 |
| A few tool calls | do it yourself | a worker costs more than it saves |

## Weak spots

**Haiku 5.5**
- Effort stays medium. Max costs 4.5-6 times more and takes 3-6 times longer, with no better result (28.12.2026: three tasks by a plan $0.70 at medium, $3.12 at max, and the large one failed only at max). At max it costs as much as Sonnet at medium.
- Keep its context under 100K tokens: above that its price is 5 times higher (`autoCompactWindow: 100000` in the agent file).
- Asked to add roles to routes, it removes or replaces the sign-in check of the route group: 3 of 4 attempts alone, at medium and at max. Say what must stay, then compare the route list.
- A large task alone: 0 of 8 at any effort. It repeats a request after a timeout.
- Parsing web pages: cuts glued part numbers wrongly, once missed a position in a top-10 list. Check numbers and prices.
- May set a global value and restore it in `finally` instead of removing the global change.

**Sonnet 5.6**
- One failure on the large task at medium (passed at low and at high). Effort changes its price by 10-40% with no visible link to the result.

**Opus 5.6 and Fable 5.2 as the master**
- The price of a chain is set by the top model and its effort, not by who works below. A short plan at medium is enough for routine work.
- Three levels (master plans, Sonnet hands out, Haiku does) cost 2.5-6 times more than two levels, with the same result.
- A subagent on the master's own model inherits its effort. Name the model in every Agent call.
- Browser steps from the main session reread the whole context: hand them to `browser`.

## Briefing and checking

- A brief has the goal, the exact files, what must stay as it is, the done criteria and what to report.
- Give the worker the right to run tests wherever possible: without it, calls that do not exist stay unnoticed.
- Check with `git diff` and tests. For uploads, sign-in and roles, green tests are not proof: check on the real server or compare the route list.

Last review: none yet.
