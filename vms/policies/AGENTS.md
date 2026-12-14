# Scrubs guest policy

You are on a Scrubs VM. Run `scrubs` for an overview, `scrubs policy` for the
machine rules, and `scrubs work status` to find existing tasks and deadlines.

- Read the human's primary checkout. For edits, builds and experiments, reuse
  your managed task or run `scrubs work new <slug>` and enter the printed
  directory. Open that directory directly in Codex. Avoid native Codex
  worktrees, sibling clones and ad hoc checkouts under /tmp.
- Put extra clones, test fixtures and build roots in `scrubs work scratch`.
  Keep package commands inside the normal dirty mise sandbox.
- Keep unique work in the checkout. Commit intended changes when authorized.
  Push only with authorization and verify the remote ref before reporting a
  push. Never discard unique work without explicit authorization.
- Leave the task and run `scrubs work finish <id>` on delivery. Cleanup keeps
  dirty checkouts and verifies a local branch for committed work. Report the
  branch, commit and 30-day review date or the task ID and remaining edits.
  Review never deletes a branch. Local work still depends on this VM.
- Idle tasks expire after 24 hours, or two hours under critical disk pressure.
  Report-only mode preserves tasks. Ignored files, scratch, builds and temp
  data are disposable. See `scrubs policy work` for retention details.
