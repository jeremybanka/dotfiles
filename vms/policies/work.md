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

All cleanup paths keep staged, modified and non-ignored untracked work in
place, even under disk pressure. Resolve outstanding changes and nested repos
before retrying. Inspect scratch and ignored files yourself. Move anything
unique into the checkout for review. Never automatically stage or discard it.

Scrubs verifies a local branch contains the commit before releasing the
checkout. If needed it creates `scrubs/<id>` in the primary repo. This also
works offline. Report local retention separately from verified publication.
Use `scrubs work status` to find the recorded branch, commit and review date.
Review after 30 days. Inspect the commit with `git show <commit>` in the
primary. After review, `scrubs work reviewed <id>` clears only the reminder.
Branch deletion requires explicit authorization. A reminder never expires
the branch and a local branch will not survive losing the VM.
