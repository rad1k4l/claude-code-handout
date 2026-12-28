# The measurements behind the defaults

Taken by the kit's author on 27-28.12.2026 with Claude Code 2.1.358, at list API prices. They explain why the kit is set up the way it is. They are not a benchmark.

## Read this first

- **Small samples.** Most cells are one run. A difference of one task is noise.
- **One person's work.** The tasks come from four private web projects in PHP and Go. Your stack and your tasks may behave differently, which is why the kit ships a log and a review.
- **How a task was judged.** Hidden behaviour-level checks, and for some tasks a try on a real web server. The author also read the solutions: a green test was not taken as proof.
- **Task names.** "Roles": add roles to routes, 8 files. "Images": an image upload, 14 files. "Large": a change across 17 files.

## Who should work under whom

Same three tasks, same checks. A tick means the check passed.

| Setup | Roles | Images | Large |
|---|---|---|---|
| Sonnet hands steps to Haiku, two runs | ✅ $0.40 and ✅ $0.62 | ✅ $0.53 and ✅ $0.57 | ✅ $1.02 and ✅ $1.12 |
| Sonnet alone, low | ✅ $0.63 | ✅ $0.71 | ✅ $1.25 |
| Sonnet alone, medium | ✅ $0.70 | ✅ $0.76 | ❌ $1.54 |
| Short plan by Opus, Haiku carries it out | ✅ $0.93 | ✅ $1.06 | ✅ $2.07 |
| Short plan by Opus, Sonnet hands steps to Haiku | ✅ $1.41 | ✅ $1.58 | ✅ $2.71 |
| Short plan by Opus, Sonnet carries it out | ✅ $1.45 | ✅ $1.74 | ✅ $2.76 |
| Opus alone, medium | ✅ $1.66 | ✅ $1.47 | not run |
| Opus alone, xhigh | ✅ $1.87 | ✅ $2.50 | ✅ $4.56 |
| Detailed plan by Opus, Haiku carries it out | ✅ $2.60 | ✅ $2.85 | ✅ $4.06 |
| Detailed plan by Opus, Sonnet hands steps to Haiku | ✅ $2.99 | ✅ $3.27 | ✅ $4.38 |
| Haiku alone: medium, high, xhigh | not run | not run | ❌ $0.32, ❌ $0.49, ❌ $0.80 |

"Short plan": at most 60 lines, no ready code, only what the one who carries it out can get wrong. It cost $0.88-1.58 at effort medium. "Detailed plan": exact files, what to change, order, pitfalls, with ready code, at xhigh. It cost $2.56-3.54, more than the whole medium task done by Opus alone.

What the kit takes from this:

- **Two levels.** With a plan, Sonnet in the middle adds $0.3-0.7 and does not change the result. Three levels cost 2.5-3 times more than Sonnet with Haiku under a short plan, and 4-6 times more under a detailed one.
- **The plan is short.** A plan that a weak worker can follow is almost the solution; asking for it in detail is the dearest row of the table.
- **The top model and its effort set the price.** Haiku's share under Sonnet was 3-22 cents a task.
- **A plan buys quality, not savings.** All six solutions of the large task made by a plan also fixed a server timeout that the task did not mention and the hidden tests did not see. No solution without a plan did.

## Haiku: effort and what it can do alone

| How Haiku works | Effort | Roles | Images | Large | Together |
|---|---|---|---|---|---|
| Alone | medium | ❌ $0.04 | ✅ $0.19 | ❌ $0.32 | $0.54 |
| Alone | max | ❌ $0.91 | ✅ $0.84 | ❌ $1.44 | $3.18 |
| By a short plan of Opus | medium | ✅ $0.05 | ✅ $0.16 | ✅ $0.49 | $0.70 |
| By a short plan of Opus | max | ✅ $0.90 | ✅ $0.88 | ❌ $1.34 | $3.12 |
| For comparison: Sonnet alone, medium | | ✅ $0.70 | ✅ $0.76 | ❌ $1.54 | $3.00 |

- Max costs 4.5-6 times more than medium and takes 3-6 times longer. At max Haiku costs as much as Sonnet at medium.
- It did not get better. Alone, at both levels, it removed the sign-in check of a route group. By the plan the large task passed at medium and failed at max.
- At max it writes 155-250 thousand output tokens a task instead of 28-83 thousand, and a request above 100K tokens of context costs it 5 times more. Hence `effort: medium` and `autoCompactWindow: 100000` in the Haiku workers.

## Effort of Sonnet

Sonnet passed the large task at low and at high and failed it at medium, one run each. Effort changed its price by 10-40% with no visible link to the result.

## Where small models are reliable

| Kind of work | What the tests showed |
|---|---|
| Search in code | Haiku found all 16 routes and all 8 places |
| Small exact edits | passed in every attempt |
| Carrying out a written plan | Haiku by the plan of Opus: 6 of 6, the large task included |
| A medium task as a whole, unattended | Haiku 7 of 8 at the time of that report |
| A large task as a whole, unattended | Haiku 0 of 8 over all reports |

## Prices used

USD per million tokens: Fable 5.2 $8 in, $0.20 cached read, $40 out; Opus 5.6 $4, $0.20, $20; Sonnet 5.6 $2, $0.10, $10; Haiku 5.5 $0.10, $0.01, $0.50, and 5 times that for a request above 100K tokens. They are in `worklog/config.json`; check them against the current price list.

## What the kit's own check added

On 28.12.2026 the packaged kit was run in real headless sessions (see the README). Two things came out that the reports had not met:

- In those sessions Claude Code 2.1.358 started `step` and `worker` in the background by itself, without being asked to, and ran `Explore` in the foreground. The log now joins the start and the report of a background worker.
- Claude Code asks before a session reads a file outside the project, and before a session changes a file under `.claude`. In a headless run both are refused, and for a file under `.claude` an explicit permission to edit did not help. The installer therefore keeps WORKERS.md in a folder outside `.claude` and adds two permissions for that one file, to read it and to change it. With them a headless session read the file and changed it.
