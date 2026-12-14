# Scrubs guest policy

You are on a Scrubs VM. Run `scrubs` for an overview, `scrubs policy` for the
machine rules, and `scrubs work status` to find existing tasks and deadlines.

- Read the human's primary checkout. For edits, builds and experiments, reuse
  your managed task or run `scrubs work new <slug>` and enter the printed
  directory. Open that directory directly in Codex. Avoid native Codex
  worktrees, sibling clones and ad hoc checkouts under /tmp.
- Put extra clones, test fixtures and build roots in `scrubs work scratch`.
  Keep package commands inside the normal dirty mise sandbox.
- Only the remote is durable. Push only with authorization. Verify the remote
  ref before claiming work is saved. Report any local-only work and expiry.
- Leave the task and run `scrubs work finish <id>` on delivery or abandonment.
  In report-only mode, finish, Claude removal and sweeps preserve tasks.
  With enforcement, finish discards even dirty and unpushed work. Idle tasks
  expire after 24 hours, or after two hours under critical disk pressure.
  Never rely on a local hold.
