# Scrubs on this Mac

Host policy is in **preview**. Check `scrubs-host work status` and the last
report at `~/.local/state/scrubs-host/latest.txt`. The installed agent reports
space and task eligibility every 15 minutes. It reviews the larger artifact
directories every six hours. Run `scrubs-host report` to refresh both now.

## Disposable work

- Respect project and rig ownership. Keep existing primary checkouts, native
  worktrees, services, databases, VM disks and backups outside collection.
- For a new isolated task run `scrubs-host work new <slug>` in the primary
  repo. Enter the printed directory or open it in the client. The new tree
  starts detached at HEAD. It does not inherit uncommitted changes.
- Use `scrubs-host work run <id> <command> ...` for a lease and task TMPDIR.
  Use `scrubs-host work scratch` inside a task for temporary output. Avoid
  standalone work in /tmp. Keep unique scripts, source media and review
  evidence in durable storage. A nested Git checkout needs separate review.
- Use `scrubs-host work handoff <id>` once for 72 hours or
  `scrubs-host work resume <id>` to renew. After delivery leave the task and
  run `scrubs-host work finish <id>`. Finish and sweep only preview release.
  Never prune unrelated Git registrations to make room. Protect detached
  history and confirm remote coverage before treating any work as published.
- Changes, nested repos, recent edits and open handles can hold a task.
  Normal review is after 24 idle hours. Below 100 GiB free, inspect growth.
  Below 50 GiB, preview idle tasks after two hours, even during handoff.
  These are alerts. Launches stay available and no task is automatically
  removed. `scrubs-host work sweep --dry-run` shows the current decisions.

## Retention for long-lived worktrees

Keep the latest accepted run, any outstanding review evidence and unique
inputs. Use one directory per run. Place a `.retain` marker in a run to keep
it off the review list. Once a replacement is accepted and a run has been
idle seven days, review it for manual disposal. Verify the project owner,
dependencies and absence of active consumers before acting. Never clear
a parent directory containing a worktree or service data.

The host watches Beluga's Zig cache (10 GiB), HCPlatform's Next and Turbo
outputs (2 GiB each), the CS16nd worker and refinery builds (10 GiB each),
and Wayfarer worker, researcher and refinery artifacts (5 GiB each).
Crossing a budget prompts review even for recent output. Coordinate cache
resets between builds. Budget, age and an ignore rule alone never grant
permission to delete. Repository, data, shared-file and active-handle markers
hold individual runs. The report samples the largest review items. Sizes
count hard-linked files once per pass and may include APFS shared blocks.

The same scan tracks growth in your top-level directories under
`/private/tmp` and lists up to five large ones. Loose files are excluded.
These directories may contain the only copy of source or review evidence.
Move original work to durable storage before considering cleanup.

The Mac registry lives under `~/.local/state/scrubs-host` and only registers
new managed tasks under `~/.local/share/scrubs-host/tasks`. Run
`just scrubs-host-install` in dotfiles to install or refresh the private
copy and LaunchAgent. To stop scheduled reports run
`launchctl bootout "gui/$(id -u)/com.jeremybanka.scrubs-host"` and move
`~/Library/LaunchAgents/com.jeremybanka.scrubs-host.plist` out of LaunchAgents.
