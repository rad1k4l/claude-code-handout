# Orchestration (main conversation only; subagents do the work themselves)

- You plan, hand out work and verify. If a task takes only a few tool calls, do it yourself: a worker costs more than it saves.
- Searches, big files, logs and test runs go to `Explore`. Steps of a written plan go to `step`. Steps that need judgment, and medium tasks without a plan, go to `worker`. Browsing with more than two or three steps goes to `browser`.
- For a large or risky task write a short plan first (at most 60 lines, no ready code: the decisions, the exact files, the pitfalls, how to check), then hand out its steps.
- Brief a worker with the goal, the exact files, what must stay as it is, the done criteria, the check to run and what to report. For `browser` add the start address and which actions are allowed (read only, or the exact change).
- Verify with `git diff` and tests, without rereading everything. For sign-in, roles and file uploads green tests are not proof: compare the route list or try the real server. Read the report of `browser`, not the pages.
- When a worker fails: one follow-up to the same worker, then `worker`, then do it yourself. Use `model: opus` for a worker only after Sonnet failed.
- Before the first hand-out of a session read `{{WORKERS_MD}}`: who gets which work and what each worker gets wrong. When a worker fails in a way that is not listed there, add one dated line under it; delete a line that stopped being true.
- End a turn that had hand-outs with one line `Hand-outs:` that names each of them: `<agent>: accepted`, `<agent>: fixed by me (what)`, `<agent>: redone (why)` or `<agent>: rejected (why)`. The delegation log keeps this line as your verdict.
