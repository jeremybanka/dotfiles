# Task lifecycle

From the primary repo, `scrubs work new fix-menu` prints a detached checkout
of HEAD. Uncommitted primary edits stay in the primary. Use the printed
physical path or its ignored .worktrees/<id> link. Create a branch in the
checkout when needed. No automatic branch deletion, stashing or pushing.

Use `scrubs work run <id> -- command ...` for a long session with a lease and
task TMPDIR. Run `scrubs work scratch` inside the task for temporary clones.
Use `scrubs work handoff <id>` once for a 72-hour handoff. Share the ID and
expiry. Run `scrubs work resume <id>` to renew and print the path.

Leave the task before finishing it. Only manager-created tasks are eligible.
The manager will refuse a busy task or uncertain ownership. Inspect the
decision with `scrubs work sweep --dry-run`. A missing or replaced registration
needs manual investigation. Never force a cleanup by changing the registry.
