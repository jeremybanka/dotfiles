# Disposable agent workspaces in Scrubs

**Design record, 2026-12-12.** See the [current implementation](../README.md#agent-workspaces-and-disk-pressure)
for the shipped commands, paths and enforcement scope.

The audit covers the running Wayforge guest.
The design applies to developer accounts on Scrubs guests. All `scrubs work`
commands, paths it manages and retention periods below are proposals.
No cleanup or deployment was part of the audit.

## Recommendation

Give each task one disposable directory. Put its checkout, scratch clones,
builds and temporary files there. Show it under the primary repo's
`.worktrees/`. Give the guest responsibility for removing it, even if the
agent crashes or forgets. The remote is the durable copy. Local changes,
commits, locks and unfinished reviews confer no permanent claim on disk.

Enforce this where the bytes accumulate. Require a recognized workspace
before starting project tools, run a collector independent of the agent,
and keep enough free space to finish a build. A worktree naming rule alone
would have missed most of the pressure on Wayforge.

## What happened on Wayforge

At about 00:05 PST on December 12, the 100 GiB Lima disk had a 97.6 GiB
ext4 root with **76.9 GiB used, 16.3 GiB available to the developer** and
33% of inodes in use. The host reported 95 GiB allocated to the disk file
and 114 GiB available on its volume. Measure guest capacity with `df` in
the guest. Trimming freed blocks serves a separate host concern.

The journal retained five boots starting November 27. On December 8 at
10:23 and 10:24, systemd failed to store two WPEWebProcess core dumps
with “No space left on device”. The journal also records 13 invocations
of `nix-collect-garbage -d` across nine dates. There is no continuous
disk series here. These events establish pressure and recurring cleanup,
without identifying what filled the last block or who created every file.

| Area             | Observed usage | What stood out                                                                            |
| ---------------- | -------------: | ----------------------------------------------------------------------------------------- |
| Developer home   |       48.3 GiB | 18 top-level Git projects plus tools, agent state and caches                              |
| Guest `/tmp`     |       14.2 GiB | Full checkouts and builds alongside 27 dirty runtime directories using 2.44 GiB           |
| Nix store        |       12.3 GiB | One current system generation, zero dead paths in a later query, several other live roots |
| `/var`           |       1.19 GiB | 477 MiB of dumps, 307 MiB Docker, 275 MiB journals, 142 MiB PostgreSQL                    |
| Wayfarer CI home |        358 MiB | Separate account, work root below 1 MiB at inspection                                     |

These are rounded allocated blocks from one root traversal. The breakdowns
below use separate measurements and overlap with this table.

### Worktrees and scratch

| Location                                    | Present linked checkouts | Allocated MiB attributable to the group |
| ------------------------------------------- | -----------------------: | --------------------------------------: |
| `~/.codex/worktrees/*/atom.io`              |                        3 |                                     644 |
| `{atom.io,create-font}/.claude/worktrees/*` |                        2 |                                   2,176 |
| `openrig/.worktrees/*`                      |                        4 |                                     645 |
| `wayforge-rig/.worktrees/*`                 |                        5 |                                       6 |
| Two separate repositories under `/tmp`      |                        3 |                                     167 |

The 14 home checkouts account for about **3.39 GiB** exclusive of other
storage categories. Another 1.19 GiB shares inodes with Scrubs' pnpm cache.
Both Claude trees had a live process working inside, including one whose
lock matched the PID and start time. Even removing every idle home tree
could therefore have yielded only about 1.26 GiB of those exclusive blocks.

Git also listed a missing, locked atom.io tree. An OpenRig directory under
`.worktrees` had no Git marker. Of 50 Codex task directories created since
October, only three contained checkouts. Two backup entries used 227 MiB.
Counting folders overstates the problem, and enumerating primary repos
alone misses independent copies.

Seven top-level task directories under `/tmp` contained eight standalone
Git repositories and the three linked trees above. Together they occupied
**6.33 GiB**. A single `du` pass in the order below counted hard links
once, assigning shared blocks to the first directory encountered. The
three create-font tasks alone account for 4.35 GiB together.

| Directory under `/tmp`             | Created |   MiB |
| ---------------------------------- | ------- | ----: |
| `atom-pr1764.01qTcI`               | Nov 27  | 1,402 |
| `atom-spa-component-prs`           | Dec 3   |   460 |
| `create-font-dprint.bXnvIWTQ`      | Dec 3   | 2,031 |
| `create-font-next-dprint.zmOt5UNL` | Dec 7   | 1,032 |
| `create-font-pr1017.4saz59KJ`      | Dec 7   | 1,395 |
| `disc-webdvd-upstream`             | Dec 2   |   164 |
| `wayforge-8073.mbusb4`             | Nov 27  |     3 |

The largest experiment included a separate WASM target. The PR checkout
had its own Cargo and pnpm data. More clones lived inside Claude
scratchpads. Two additional Git files in a temporary
DVD checkout were submodules. Incomplete `.git` directories existed at both
`~` and `/tmp`. A marker alone proves neither Git identity nor ownership.

Of 3,137 developer-owned top-level temporary directories, 2,774 had directory
mtimes older than ten days. A sample of 500 test directories together used
just 20 MiB. The daily tmpfiles service ran, with ages of 10 days for
`/tmp` and 30 for `/var/tmp`. [Tmpfiles checks multiple timestamps](https://www.freedesktop.org/software/systemd/man/latest/tmpfiles.d.html)
and ages entries individually. An old parent can contain newer files.
It cannot reliably retire an entire Git task as one unit.

### Other recurring costs

- **Primary repos** held about 16.25 GiB exclusive of the linked trees
  and other categories. This includes 7.71 GiB in `node_modules`, 3.31 GiB
  in `target`, 2.37 GiB in `artifacts`, 674 MiB in `.scratch` and 402 MiB
  in `.turbo`. Galley's `target` alone used 2.09 GiB. The primary Git
  directories totaled about 297 MiB despite 1,109 local branches.
  Deleting branches indiscriminately would buy little.
- **Tools and caches** included 5.15 GiB of mise data with 17 Node and
  20 pnpm installation entries. The Scrubs pnpm cache measured 4.95 GiB
  independently, including 4.02 GiB in `v11/files`. It contains more than
  metadata. The separate user pnpm directory measured 4.64 GiB, sharing
  about 1.65 GiB with primary dependencies. Seven `.pnpm-store` directories
  were visible, including one directly under `/tmp`. The
  [October audit](../tasks/open/0008-design-same-mount-dirty-workspace-habitat.pug)
  found 21 stores. The samples do not establish a trend.
- **Nix** still treated `~/result` from November 9 as a root for a 26.05
  system. The running and booted systems were the same 26.11 build.
  Subtracting the closures of all other observed roots left 961 paths
  measuring **5.26 GiB** unique to that link. Nine roots inside one
  Claude scratchpad collectively retained another 250 MiB by the same
  method. Other live references and hard links can reduce actual savings.
- **Durable state** included 1.90 GiB of Codex sessions, a 952 MiB thread
  history database, 1.71 GiB under `~/.claude` and 1.29 GiB under
  `~/.openrig`. Keep agent state, credentials and service data outside
  workspace cleanup.

[free.nu](../free.nu) already handles selected caches, mise, pnpm, Nix and
trim. It skips runtime and pnpm cleanup while dirty processes are active.
Ten bubblewrap processes were present. It has no task lifecycle, cannot
release live Nix roots and intentionally leaves global pnpm stores alone.
Scheduling its full destructive mode would also discard rollback generations.

### How to read the numbers

I compared guest `df`, `du -x`, Git worktree registrations, on-disk Git
markers, process working directories, locks, timers, journal entries and
Nix roots via `limactl shell wayforge`. The separate home and temporary
file census counted allocated blocks by device and inode, excluding links
across categories or outside the scan from exclusive figures. Around
4.76 GiB fell into this shared bucket. Six paths were inaccessible or
changed during the unprivileged walk. The guest was busy. Treat sizes as
estimates, and remeasure free space after each action. No fetch, chat
content review or remote verification was needed.

## Proposed machine contract

Use one short instruction block for both agents, generated from the
versioned Scrubs policy. Make this the entire everyday workflow.

> Primary checkouts belong to the human. For changes, builds or experiments,
> reuse the current managed task or run `scrubs work new <slug>` from the
> repo and enter the path it prints. Run `scrubs work status` to see the
> checkout, scratch path and expiry. Use `scrubs work scratch` for extra
> clones, downloads, build roots and test fixtures. Never create a second
> checkout elsewhere or lock one for safekeeping.
>
> Only the remote is durable. Push only when authorized, and verify the
> intended remote ref before saying work is saved. Otherwise report that
> the work is local and when it expires. Idle work expires after 24 hours,
> or as soon as two hours under critical disk pressure. Leave the directory and run
> `scrubs work finish <id>` when the task is delivered or abandoned. It
> discards local work. If a handoff is pending, give the next agent the ID
> and expiry. A crash or forgotten task is cleaned up automatically.

Reading and inspecting a primary is fine. A new permanent repo is an
explicit human choice. A task in a repo without a remote still expires.
No automatic push, stash, backup branch, tarball or indefinite hold.

### One task, one owner

For example, a task started from `~/atom.io` would look like this.

```text
~/atom.io/.worktrees/fix-1842-a91e  ->  ~/.worktrees/<repo-id>/fix-1842-a91e/tree
~/.worktrees/<repo-id>/fix-1842-a91e/
    tree/          Git linked checkout
    scratch/       temporary clones, experiments and build outputs
    tmp/           disposable temporary files
```

Use absolute link targets, generated unique IDs and the real primary's
identity. Resolve the physical path before running tools. Put only the
individual links inside the primary and ignore `/.worktrees/` in the
guest's generated Git excludes. Verify effective ignores at enrollment.
Only four of the 18 projects already ignored that prefix. Preserve existing
entries and refuse collisions. Do not edit project files or macOS defaults.

This separation matters because [dirty-exec.sh](../templates/dirty-exec.sh)
binds the whole current worktree read-write. Physical checkouts under the
primary would expose every sibling to a dependency running there. Keep
the manager's registry and other tasks outside all project binds. The
links are for browsing in clean space. They grant no dirty access. Treat
them as untrusted display data, never deletion targets.

### Where enforcement lives

1. **Install once in dotfiles.** Add a shared NixOS module imported by
   [configuration.nix](../configuration.nix), a versioned policy and one
   clean `scrubs work` executable. Derive the account from
   `scrubsGuestUser`. Install the effective policy under `/etc/scrubs/`.
   Expose its path, version, thresholds, task list and exceptions through
   `scrubs work status` from any directory. Give every decision a reason.
   Keep project overrides in versioned shims. Exclude CI and seed accounts.
2. **Reach fresh sessions directly.** Use the same generated text in
   [Codex system config](https://developers.openai.com/codex/config-basic/)
   at `/etc/codex/config.toml` through
   [developer_instructions](https://developers.openai.com/codex/config-reference/)
   and in [Claude's managed memory](https://code.claude.com/docs/en/memory)
   at `/etc/claude-code/CLAUDE.md`. Check for higher-priority overrides and
   verify actual loading in new CLI and SSH app sessions. If an installed
   Codex client ignores system config, converge a marked block in the
   effective [Codex home instructions](https://developers.openai.com/codex/guides/agents-md/)
   through [guest-apply.sh](../templates/guest-apply.sh), accounting for
   `AGENTS.override.md` and alternate homes. Preserve personal text,
   auth and history. Flag unsupported clients explicitly.
3. **Resolve contradictory instructions at their source.** Wayforge had
   OpenRig-managed `~/AGENTS.md` and `~/CLAUDE.md`, no global instructions
   in the default agent homes and no managed files under either system
   config directory. The rig's `CULTURE.md` requires preservation of
   unique unpushed work. Change that source to defer to the machine for
   disposable workspaces and regenerate its copies before enforcement.
   Keep the rule for durable primaries. Codex project discovery starts at
   the Git root, so a home-level file alone misses ordinary repo launches.
4. **Route native entry points.** Pair Claude's
   [WorktreeCreate and WorktreeRemove hooks](https://code.claude.com/docs/en/hooks)
   with the manager. For Codex, default to opening the managed checkout
   as an existing directory. The [desktop worktree manager](https://developers.openai.com/codex/app/worktrees/)
   has its own location, snapshots and retention controls. Test remote
   creation separately. Where supported, configure a dedicated native root
   and enroll verified new trees through an adapter before first use.
   Leave removal to the owning client until coordinated disposal is proven.
   Otherwise disable that launch route in the supported workflow and
   direct users to open a managed directory. Never relocate an active tree
   or have two collectors race over it.
5. **Gate expensive work.** Enroll human primaries once by canonical path
   and Git common directory. The clean launcher checks the registry before
   starting a dirty runtime. Allow registered tasks, their declared scratch
   repos, and explicitly enrolled human or service contexts. In managed
   agent mode deny installs and builds in primaries. Reject unknown clones,
   linked trees and arbitrary temporary repos with the exact recovery
   command. Apply the check to local-bin proxies too. Give bootstrap,
   validation fixtures and CI separate scoped registrations. Do not infer
   permission from a writable marker, path prefix or environment variable.
6. **Contain temp output.** Set task-scoped `TMPDIR` for managed clean
   commands. The installed dirty launcher currently binds the guest's
   **entire** `/tmp` and sets `TMPDIR=/tmp`. In managed runs, bind just
   that task's dirty temp directory there, separating clean and dirty
   scratch. Explicitly provide required runtime/cache mounts. Test sockets,
   browser tools, build helpers and package managers before switching.
   Never expose the registry, clean auth, common Git directory or sibling
   trees to solve a dependency failure. Keep package execution in dirty mise.

The launcher can enforce admission for the tools it starts. A user with
ordinary shell access and passwordless sudo can bypass a PATH wrapper,
create files directly or invoke Git by absolute path. Scan for drift
independently. To **prevent** arbitrary off-policy writes, run agent
commands in a restricted mount namespace or separate account with writable
access only to the task and named caches, no sudo, and mediated clean Git
operations. Make this the supported execution path for strict mode,
including remote app shells. Test it before claiming host-wide enforcement.
Prompt text and [Git checkout hooks](https://git-scm.com/docs/githooks)
cannot provide this guarantee.

## Expiry and pressure

Start with these defaults for the 100 GiB guest. Tune them against a week
of observed peak use. Use available bytes on the guest filesystem.

| Event                               | Action                                                                                                                                                                        |
| ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Task starts or resumes              | Issue a 24-hour lease. Display its absolute expiry. An attached session renews while active.                                                                                  |
| Task explicitly finished            | Release and collect immediately when the last user exits.                                                                                                                     |
| Crash, disconnect or forgotten task | Collect after the lease expires. An explicit handoff can extend it once to 72 hours from handoff.                                                                             |
| Below 20 GiB available              | Sweep expired tasks and idle managed caches. Show the largest owners and skipped reasons.                                                                                     |
| Below 10 GiB                        | Also reclaim abandoned tasks idle for at least two hours, oldest first. Stop early at 20 GiB. Refuse new heavy tasks if still below 10 GiB. Keep recovery and push available. |

Display the two-hour pressure rule at creation. A handoff also yields to
critical pressure. Wayforge would be in the first pressure tier today.
Never evict a live task. If live work alone fills the disk, reject new
allocations and report the owners. Thresholds cannot cap a single running
build. For a hard ceiling, put managed scratch on a bounded filesystem
or use filesystem project quotas after checking guest support.

Run the same planner on demand, before allocation, and from a persistent
15-minute systemd timer as the developer, including after reboot. Sample
free space each run. Reserve large directory scans for daily inventory
or pressure. Keep a bounded journal of bytes before and after, age,
ownership and action. Surface persistent skips in status. No per-task
approval queue or notification on routine success.

### Safe automatic deletion

- Record the owner, task ID, canonical roots, filesystem identities, Git
  common directory, worktree ID, any manager-created ref and lease outside
  the checkout. Serialize creation, attach, finish and sweep per task. A
  running command holds a shared lock. Collection needs exclusive access.
  Revalidate after locking. Check live sessions, process start identities,
  working directories, open files and mounts. Treat uncertainty as busy.
  A crashed session's PID or stale Git lock is not a lease.
- Reject replaced paths, symlink traversal, nested mounts, unregistered
  trees and mismatched Git back-pointers. Use directory-relative operations
  with no symlink following. Never execute project scripts, hooks, filters
  or package managers in the clean collector. Use trusted Git with sanitized
  config and verified metadata. If safe removal cannot be established,
  skip with a visible reason.
- For expired managed trees, use [Git worktree removal](https://git-scm.com/docs/git-worktree)
  with force for local changes. Clear only verified manager locks after
  liveness checks. Handle owned nested trees first. Remove the task's
  scratch, owned Nix output links and display link. Prefer detached HEAD.
  Delete only a manager-created disposable ref still at its recorded tip
  and unused elsewhere. Never prune arbitrary branches or unrelated Git
  registrations. Local commit objects can remain until normal Git GC.
- Persist partial progress and retry idempotently. `scrubs work sweep --dry-run`
  prints the same plan without mutation. Route the workspace phase of
  [free.nu](../free.nu) through this planner. Keep its broader maintenance
  actions separate from the timer.

## Keep other growth bounded

| Owner                           | Proposed rule                                                                                                                                                                                                                                                                                            |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Dirty runtime profiles          | The runtime key includes the absolute project root. Every new task can create a new synthetic home. Record its cache keys at launch, lease per key, and reclaim idle task profiles at teardown. Sweep other rebuildable profiles after seven idle days. A busy project should only protect its own keys. |
| Primary dependencies and builds | Move new agent builds into tasks. Allow a repo to opt into a reviewed list of reproducible outputs for idle cleanup after seven days. Prove paths are untracked, ignored, unused and safe to rebuild. No generic deletion of `artifacts`, `target`, `.scratch` or `node_modules`.                        |
| pnpm and mise                   | Retain [the existing store guards](../templates/prune-pnpm-stores.sh). Prune per project in dirty space. Audit the contents of each shared cache version before automating expiry. Keep the global store and unknown layouts intact. Review unused mise versions weekly against enrolled project pins.   |
| Nix                             | Put experimental output links inside task scratch. Follow expiry with ordinary dead-path collection under pressure. Keep system generation retirement a separate rollback decision. Report external roots by retained size.                                                                              |
| Other temporary data            | Leave system tmpfiles rules intact. Fix high-volume test fixtures at their source and scope browser profiles to tasks. Report unmanaged top-level consumers by bytes. Never recursively sweep guest `/tmp`.                                                                                              |

## Rollout on Wayforge

1. **Recover headroom first.** Check whether the old `~/result` is still
   an intended rollback or build reference. If retired, release just that
   link, collect dead paths and remeasure. Next review the seven temporary
   task roots as units. Compare with live owners, including running shells
   and dirty commands. Recheck available space after each group. Leave
   both active Claude checkouts alone.
2. **Inventory once, then automate.** Install in report-only mode. Record
   the 18 primaries. Three had no configured remote, including
   `wayforge-rig`, where five November trees were locked. Reconcile the
   missing atom.io registration, orphan OpenRig directory, local-only repos
   and existing native worktrees in a single migration manifest. Offer
   bulk adoption with a visible deadline for verified disposable entries.
   Do not retroactively authorize deletion merely by recognizing a name.
3. **Canary for a week.** Track minimum free GiB, bytes by owner, peak
   task growth, oldest expired lease, skipped reasons and off-policy
   creations. Dry-run the timer through a reboot and repeat bootstrap.
   Confirm no unrelated home state changes. Enable automatic disposal for
   new managed tasks first, then migrated entries as their deadlines pass.
   Block unregistered execution after validating the supported clients.
4. **Make success measurable.** Every fresh agent must be able to name the
   creation command, storage location and expiry without prompting. Every
   expired idle task should disappear within one timer interval. No active
   task, primary, unrelated lock, credential, agent history or CI checkout
   may be removed. Investigate recurring low space by owner, then adjust
   the budgets. To roll back, stop the timer and return admission to
   report-only mode. Deleted local work is unrecoverable by design.

### Tests before enabling deletion

Run on disposable guests and fixture repos. Cover fresh Codex CLI, Desktop
over SSH, Claude CLI and native worktree flows in a primary, nested directory
and linked tree. Include a conflicting project instruction and a custom
agent home. Verify policy discovery, the actual admission decision and
the effective dirty mounts independently.

Exercise concurrent attach versus sweep, session crashes, reboot with PID
reuse, stale locks, unpushed commits, dirty and detached checkouts, no
remote, missing directories, symlink swaps, submodules, hard links, malicious
Git config, interrupted removal and pressure with only busy tasks. Verify
the collector never runs repo code. Repeat the existing pnpm and boundary
tests. A dirty task must see neither another checkout nor clean credentials,
even when launched from a primary or through a local binary proxy.
