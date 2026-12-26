# Scrubs

This directory models `scrubs` as a reusable personal base environment on top
of Lima and NixOS, not as a repo-built disk image.

The intended layering is:

- macOS is the trusted thin client
- a generic NixOS image is the disposable substrate
- `scrubs-base` is your personal CLI home inside that substrate
- project-specific tweaks can be layered on top later

## Mission

Scrubs is a macOS developer's last line of defense.

Stowaway malware programs in the package ecosystems we use every day, such as
`npm`, `jsr`, and `cargo`, should not reach our development machines, but they
want to, and it is safer to assume that the smartest among them eventually
will. When that happens, the goal is not to pretend the risk never existed.
The goal is to keep the blast radius small.

Scrubs exists to make that outcome practical: a convenient local developer
environment, running at native speed, without handing ambient secrets to every
tool you try. The working hope is simple: if hostile dependency code lands in
your workflow, it should not get far.

## Security Posture

Scrubs is a boundary-hardening tool, not a perfect isolation story.

Its current strong path is:

- macOS remains the trusted thin client
- clean-space credentials are host-sourced and sealed at rest in the guest
- dirty package-manager workloads are pushed through an explicit sandboxed path
- ordinary developer workflows stay convenient enough to be the default

The current design is intentionally aimed at "stowaway malware in ordinary
developer tooling should not reach very far," not at "a fully compromised guest
account or guest root should still be unable to recover secrets."

## Caveats

Scrubs inherits meaningful trust and maintenance assumptions from the guest OS
and package base it stands on.

The important caveats today are:

- scrubs inherits the security weaknesses of NixOS and the pace of the pinned
  `nixpkgs` inputs it depends on
- urgent upstream security fixes may not land on the cadence you would expect
  from a faster-moving distro or package channel
- the Nix store is clean space; binaries and libraries you install from it are
  treated as trusted code in this model
- the current sealed-secret design is strong against the dirty-runtime
  boundary, but it is not meant to survive a full clean-guest compromise

## Why This Shape

We explored two broad approaches:

1. host-built NixOS images via `darwin.linux-builder`
2. a generic bootable NixOS seed image plus first-boot convergence inside Lima

The host-built path was abandoned because it depended on host-global privileged
Nix setup and behaved like pet infrastructure.

The current model uses:

- one reusable seeded base image
- disposable per-project Lima guests cloned from that base
- a shared `scrubs` guest config applied inside the guest

On Apple Silicon, Lima's `vz` backend is the practical default. In local
testing it removed the heavy idle CPU overhead we saw under `qemu` while
keeping the VM isolation model intact.

## What Gets Applied

`scrubs-base` currently converges the guest onto:

- your `git` config
- your `nushell` config
- your `mise` config
- clean shells that stay Nix-first while `mise`-backed tools are proxied through the scrubs dirty-runtime launcher
- optional sealed clean-auth wrappers for `gh` and `codex` when host secrets are configured
- a pinned, headless Playwright MCP browser for Codex tasks
- a persistent dirty-only Bun package cache plus a conservative eight-request
  install concurrency limit
- a writable `mise` cache under `/tmp` so sandboxed commands stay quiet
- `git`, `nushell`, `mise`, `bun`, `codex`, `claude`, and common CLI utilities
- hardened SSH defaults inside the guest

It does not assume the cloned project owns a flake.

## Project-local Node commands and completion

Scrubs exposes executables from the nearest ancestor `node_modules/.bin` through
sandbox launchers. Search stops at the current Git worktree root. Both direct
commands and their completion requests use the same directory selection; local
packages cannot shadow clean system commands.

With Nushell 0.116+, register a Comline CLI once using
`comline-completion add break-check`. Registration persists across guest bootstrap
and follows the package version selected by the current directory. No clean
shell autoload directory is exposed to dirty package installers. See the
[Nushell integration documentation](../home/.config/nushell/README.md) for PATH
precedence, completion registration, limits, and validation commands.

## Guest-Home Convergence Policy

On repeat bootstrap, scrubs treats guest-home state in three classes:

- exact scrubs-managed state:
  declared in [`guest-home-policy.nuon`](./guest-home-policy.nuon) as a split
  between payload-converged paths and runtime-generated helper paths. Today
  that includes the scrubs-owned git, `mise`, and Nushell config surface, the
  managed shell entrypoints, the helper subtree at
  `~/.local/libexec/scrubs/`, the sealed clean-auth subtree at
  `~/.local/share/scrubs/clean-auth/`, the generated dirty-runtime helper root
  at `~/.local/share/scrubs/helper-root/`, and the scrubs-owned launcher links
  in `~/.local/bin/`
- preserved durable operator state:
  also declared in [`guest-home-policy.nuon`](./guest-home-policy.nuon). Today
  that includes project working trees, guest-local Codex state in `~/.codex/`,
  guest-local Claude Code state in `~/.claude/` and `~/.claude.json`,
  preserved pre-scrubs shell backups such as `~/.bashrc.pre-scrubs`, and
  guest-local Nushell history such as `~/.config/nushell/history.txt`. Bun's
  package cache is also preserved under
  `~/.local/share/scrubs/dirty-cache/bun/install/cache`; dirty processes see
  only that exact cache directory at Bun's normal synthetic-home path, not the
  surrounding real-home state
- out of scope:
  any other guest-home content not claimed above remains the operator's
  responsibility and is not treated as declared scrubs state

This split is deliberate. Bootstrap should remove retired scrubs-owned
artifacts from the exact managed surface, but it should not wipe unrelated
guest-local work just because a guest is re-bootstrapped in place.

## Agent workspaces and disk pressure

Developer bootstrap installs [the Scrubs CLI](workspaces/scrubs.py), the
[machine policies](policies/AGENTS.md) and a persistent 15-minute timer.
Run `scrubs` for a summary or `scrubs policy` to read the manual. From the
host, try `limactl shell wayforge -- scrubs work status --sizes`.

From a primary repository inside the guest, use this Bash workflow.

```bash
tree="$(scrubs work new fix-menu)"
id="$(basename "$(dirname "$tree")")"
scrubs work run "$id" -- codex
scrubs work status
scrubs work sweep --dry-run
```

You can also enter the printed directory directly or open it as an existing
project over SSH. The checkout starts detached at HEAD. The ignored link
`<primary>/.worktrees/<id>` points to `~/.worktrees/<id>/tree`. Scratch
clones, temporary files and dedicated dirty runtime profiles live next to
that tree. Only the current project, task's dirty temp and the usual
sandbox helper and cache mounts enter dirty space. The registry stays in
`~/.local/state/scrubs-work` outside all task binds.

**Cleanup preserves local commits and refuses dirty checkouts.** Leave the
task and use `scrubs work finish <id>` to release it. The Claude removal
hook, timer and `free.nu` use the same checks. A task expires after 24 idle
hours. Below 10 GiB available, tasks idle for two hours can be reclaimed
until 20 GiB is available. A one-time `scrubs work handoff <id>` extends
normal retention to 72 hours. See `scrubs policy storage` for the pressure
rules. The collector checks task and Git directory identities, back-pointers,
mounts, shared leases and developer process handles. It removes only the
registered task and its private Git administration directory. It runs no
Git hooks or package code and never deletes branch refs.

Before removing a checkout, Scrubs verifies that a local branch contains
its commit. It reuses an existing branch or creates `scrubs/<id>` without
moving any existing ref. Staged changes, tracked edits, untracked files
outside Git ignores, nested repositories, unsupported index entries and
earlier detached commits without a safe home block collection. Use
`scrubs work sweep --dry-run` to see why an expired task was skipped.
Preserve any unique files before finishing. Ignored outputs, ordinary
scratch files, temporary files and runtime profiles are disposable.

`scrubs work status` shows the repository, branch, commit and review date
for newly retained branches and local changes to existing branches. A
remote-tracking ref containing the commit suppresses the reminder for an
existing branch. The collector works offline and cannot verify publication.
Inspect the recorded commit with `git show <commit>` in the primary.
After 30 days the reminder becomes due and stays visible until acknowledged
with `scrubs work reviewed <id>`. Acknowledgment clears only the reminder.
Never discard unique work or push without explicit authorization. A local
branch survives task cleanup but losing the VM still loses local-only work.

[The NixOS module](modules/clean-scrubs.nix) installs the same short
instructions in Codex system config and Claude managed memory, plus Claude
worktree creation and removal hooks. Open managed checkouts directly in
Codex. Native Codex worktrees have their own lifecycle. Keep the OpenRig
requirement to protect unique local work when finishing a task.
Check fresh clients for conflicting custom instructions after installation.

The launcher denies unmanaged linked trees and requires managed tasks for
recognized agent sessions, including local Node proxies. It recognizes the
clean wrappers, common client environment markers and process ancestry.
Human primary checkouts and separate CI users retain their existing access.
These checks cannot prevent an unrestricted shell from writing elsewhere.
Legacy checkouts, unrelated scratch and system generations are never
automatically adopted. See the [Wayforge audit and design](docs/agent-workspaces.md)
for the evidence and remaining ideas.

The Wayforge and TFR shims set `scrubs.workspaces.reportOnly = true;` for
their initial rollout. Other developer guests enforce the policy unless
their shim opts into preview. Preview warns on unmanaged admission and preserves managed
tasks during sweeps, explicit finish and Claude removal. Deadlines still
advance. Review `scrubs work sweep --dry-run` before turning off preview,
since the first live sweep can collect tasks that expired during preview.
Inspect `journalctl -u scrubs-workspaces` for decisions. Re-bootstrap and
restart sessions to pick up policy changes. Generic base image builds
leave the manager disabled.

Run `python3 -B -m unittest discover -s vms/tests -p test_workspaces.py`
on Linux for the full fixture suite. `just scrubs-validate` also runs the
[guest probe](tests/test_workspaces_guest.sh) before and after repeat
bootstrap on the disposable validation guest.

## Guest package-store cleanup

Bootstrap collects unreferenced Nix store paths before applying guest-home
configuration and again after the restarted guest is reachable. It reports
guest disk usage and trims free blocks back to the host's sparse Lima disk.
This collection preserves all profile generations, including rollback
systems; it does not prune project dependencies or durable home state. A
Nixpkgs upgrade still needs room for the running and new system closures to
coexist. If the guest is full of worktrees or retained generations, use the
explicit cleanup below rather than repeatedly retrying bootstrap.

Run `nu ./vms/free.nu <instance> --dry-run` to inspect cleanup, then omit
`--dry-run` to apply it. The pnpm step discovers both `<project>/.pnpm-store`
and `<project>/node_modules/.pnpm-store`, including stores in deeply nested
worktrees. It skips the managed task root so maintenance cannot renew
leases. On policy-enabled guests it leaves linked checkouts to their owner.
It does not descend into installed dependencies or tool caches.

Each store is pruned from its package root through `scrubs-dirty-exec pnpm`,
using that project's mise-managed version and an explicit `--store-dir`.
This matters when an older root store and a newer nested store coexist:
changing directory alone can select the newer store and leave the old cache
untouched. pnpm removes unreferenced cache files while installed hard links
remain usable; a later install may need to fetch pruned packages again.

Cleanup skips pnpm pruning while dirty-space processes are active. It also
skips symlinked stores and store-version directories, orphan stores without a
package manifest, and global virtual stores whose registry includes projects
outside the current worktree. A pnpm
failure is reported and makes `free.nu` fail instead of reporting success.
Dry-run never invokes pnpm. The global `~/.local/share/pnpm/store` remains
intact: its project registry can refer to projects outside any one dirty
sandbox, and pruning its global virtual store with an incomplete project
view can remove live entries.

The current dirty habitat intentionally retains per-project pnpm stores.
A shared writable cache introduces trust between the projects that use it,
and a separate cache bind mount does not enable hard links across the
workspace mount. The generic same-mount habitat design is tracked in
`tasks/open/0008-design-same-mount-dirty-workspace-habitat.pug`; this cleanup
change does not expose the real home, clean credentials, or global package
stores to dirty commands.

pnpm's metadata and `dlx` cache are shared across dirty runtime profiles through `~/.local/share/scrubs/dirty-cache/pnpm`, mounted at the synthetic home's `~/.cache/pnpm`. This is a dedicated dirty cache, separate from the clean host's pnpm cache and credentials. pnpm retains its versioned cache layout; project package stores and explicit `cache-dir` overrides keep their existing behavior. Existing runtime profiles use the mount on their next invocation, without a profile rebuild. Older profiles may still contain hidden metadata copies on disk; those can be removed once no old sandbox process is using them.

`python3 -B vms/tests/test_pnpm_shared_cache_guest.py` tests two distinct sandbox profiles against a local registry: the second install must reuse metadata even when the registry rejects new metadata requests, while each project retains its own package store and clean-home data stays hidden. It requires installed pnpm 12.16.1 and Node 26.13.0; `SCRUBS_TEST_PNPM` and `SCRUBS_TEST_NODE` select other installed versions, and `SCRUBS_TEST_PROXY` selects a staged launcher. No public registry requests are made.

Regression checks:

```sh
python3 -B -m unittest discover -s vms/tests -p 'test_pnpm_cleanup.py'
python3 -B -m unittest discover -s vms/tests -p 'test_bootstrap_store_maintenance.py'
```

`tests/test_pnpm_cleanup_guest.sh` additionally tests offline installation and
pruning through a real bootstrapped guest sandbox. It requires already installed
mise versions pnpm 12.8.1 and Node 26.10.0, creates an isolated temporary Git
project, and verifies exact store selection, usable installed dependencies,
and continued isolation from clean home data.

## Bootstrap Model

`bootstrap.nu` no longer depends on `darwin.linux-builder`.

Instead it:

1. boots a generic NixOS image with Lima
2. copies a minimal scrubs payload into the guest
3. runs `nixos-rebuild switch` inside the guest
4. leaves you with a disposable VM that still feels like your environment

On Apple Silicon macOS, the scrubs runtime path now defaults to Lima's `vz`
backend rather than `qemu`. In local testing, `vz` reduced hot-idle host CPU
from hundreds of percent under `qemu` to effectively idle.

## Current Status

What is working well today:

- reusable `aarch64` NixOS guests on Lima
- SSH bootstrap into fresh cloned guests
- Lima guest agent support
- shared `git`, `nushell`, `mise`, and common CLI setup inside the guest
- efficient runtime behavior on `vz`

What is still rough:

- JavaScript runtime management is not yet especially elegant on NixOS guests
- some repos may still want a more Nix-native runtime path than pure `mise`
- a few SSH/bootstrap compatibility workarounds are still intentionally present

## Requirements

- `lima` installed on macOS
- an OpenStack-compatible NixOS base image with cloud-init support
- a guest image that allows the bootstrap user to `sudo` without interaction

Lima’s own guest requirements are important here: for a Linux image to work
well, it needs `cloud-init`, `sudo`, and a few supporting tools preinstalled.
Source: [Lima FAQ](https://lima-vm.io/docs/faq/).

## Create a Native ARM Seed Image

If you do not already have an `aarch64` NixOS base image, create one once from
the official NixOS ARM installer ISO.

This installer path is best treated as a factory-bootstrap or disaster-recovery
flow, not as the normal way to pick up routine security updates.

The current scaffold is pinned to the official NixOS 25.11 minimal ARM ISO
released on April 18, 2026:

- [Release page](https://releases.nixos.org/nixos/25.11/nixos-25.11.9418.c7f47036d3df)
- [Direct ISO URL](https://releases.nixos.org/nixos/25.11/nixos-25.11.9418.c7f47036d3df/nixos-minimal-25.11.9418.c7f47036d3df-aarch64-linux.iso)

If you want a convenience fetch for the latest stable ARM minimal installer
instead of manually hunting the URL each time, use:

```sh
just download-latest-iso
```

That downloads from the `nixos-25.11` channel by default and stores the ISO in
`~/Library/Caches/scrubs` together with a resolved release URL file and a local
SHA-256 sidecar.

To boot the seed installer:

```sh
SCRUBS_SEED_ISO="https://releases.nixos.org/nixos/25.11/nixos-25.11.9418.c7f47036d3df/nixos-minimal-25.11.9418.c7f47036d3df-aarch64-linux.iso" \
just seed
```

The installer flow intentionally still uses `qemu` plus a repo mount so you can
run the seed helper scripts from the live ISO. The reusable scrubs guest you
boot afterward defaults to `vz`.

That mounts [`vms/seed`](/Users/jem/dotfiles/vms/seed) into the
installer VM at `/mnt/host-scrubs-seed`.

If `~/.lima/scrubs-seed/iso` already exists, `just seed` reuses that local
installer artifact instead of downloading the ISO again.

If no ISO is specified, `just seed` next looks for a central cache file at:

```sh
~/Library/Caches/scrubs/nixos-minimal-aarch64.iso
```

It also normalizes `~`, `$HOME/...`, and `${HOME}/...` if those are passed in
`SCRUBS_SEED_ISO`.

Inside the installer console, run:

```sh
sudo -i
/mnt/host-scrubs-seed/install.sh
```

After installation finishes, boot the installed guest and export the reusable
base image. Export requires SSH access for cleanup and stops the guest itself:

```sh
just export-seed-image scrubs-seed /absolute/path/to/nixos-base-aarch64.qcow2
```

## Refresh an Existing Base Image

Once you already have a working base image, routine Linux and NixOS updates do
not need a fresh trip through the live installer.

Instead:

1. update the pinned `scrubs` Nix inputs or guest modules in this repo
2. boot the existing base image as a normal disposable `scrubs` guest
3. apply the current flake inside that guest
4. export the refreshed disk as a new qcow2

The helper script for that flow is:

```sh
just refresh-base-image \
  /absolute/path/to/current-base.qcow2 \
  /absolute/path/to/refreshed-base.qcow2
```

With no arguments, `just refresh-base-image` reads `vms/images/scrubs.qcow2`
and writes `vms/images/scrubs-next.qcow2`. It uses the existing `vms/flake.lock`;
it does not update the pins. The temporary instance must not already exist,
and the output must be a new file. Refresh uses the generic base configuration
without project shims, host credential injection, or Tailscale enrollment.

**Export erases all user data in the guest's `/home/*` and `/root`. Only export
disposable seed or maintenance guests.** It removes credentials, bootstrap
payloads, SSH host keys, machine ID, Tailscale state, and random seeds; cleans
cloud-init; garbage-collects the Nix store; and trims free space. Cleanup or
shutdown errors abort export. Conversion writes to a temporary file and must
pass `qemu-img check` before the candidate is published.

Before promoting a candidate, boot a fresh disposable guest from it and verify
its unique machine ID and SSH host keys, absence of inherited credentials and
Tailscale identity, and successful bootstrap. The existing regression suite
can then exercise authenticated bootstrap, repeat bootstrap, and the dirty
boundary with an explicit candidate path:

```sh
SCRUBS_VALIDATE_SOURCE_IMAGE="$PWD/vms/images/scrubs-next.qcow2" \
SCRUBS_VALIDATE_INSTANCE_NAME=scrubs-image-validation \
just scrubs-validate
```

After validation, preserve the current image under a dated rollback filename
and rename the candidate to `scrubs.qcow2`. Existing guests keep their own
disks; promotion affects newly created guests. Keep one rollback image until
the refreshed image has proven reliable. `just scrubs-image-export-test` runs
the export failure-boundary tests without creating a VM.

By default this uses `SCRUBS_REFRESH_VM_TYPE=vz`, because this is just a normal
native-arch Linux guest boot and does not depend on the live ISO path.

If you want to keep the temporary maintenance VM around after export for
inspection, set:

```sh
SCRUBS_REFRESH_DELETE_INSTANCE=false \
just refresh-base-image \
  /absolute/path/to/current-base.qcow2 \
  /absolute/path/to/refreshed-base.qcow2
```

## Configure the Base Image

Copy [`settings.env.example`](./settings.env.example) to `vms/settings.env` and
set your base image path or URL.

```sh
cp ./vms/settings.env.example ./vms/settings.env
```

Then edit `vms/settings.env` to point at your generic NixOS image.

If you want bootstrap to pre-provision clean-space auth for `gh`, `codex`, or
guest-side Tailscale, you can point scrubs at host-side secret sources:

```sh
SCRUBS_GH_TOKEN_KEYCHAIN_SERVICE__PERSONAL=scrubs-gh-token-personal
SCRUBS_GH_TOKEN_KEYCHAIN_ACCOUNT__PERSONAL=github.com
SCRUBS_TAILSCALE_OAUTH_SECRET_KEYCHAIN_SERVICE=scrubs-tailscale-oauth-secret
SCRUBS_TAILSCALE_OAUTH_SECRET_KEYCHAIN_ACCOUNT=tailscale
SCRUBS_TAILSCALE_TAGS=tag:scrubs
SCRUBS_CODEX_AUTH_JSON_PATH=~/.codex/auth.json
```

For GitHub, a direct `SCRUBS_GH_TOKEN` value is also supported, but the
intended strong path is host-password-manager sourcing. For Codex, the strong
path is the host ChatGPT login bundle from `~/.codex/auth.json` or an explicit
`SCRUBS_CODEX_AUTH_JSON_PATH`; scrubs does not use API-key auth for Codex in
the guest path. For Tailscale, the intended host input is an OAuth client
secret with the `auth_keys` scope stored in the macOS Keychain as one global
scrubs secret. When
configured, bootstrap seals guest-local auth artifacts and installs the clean
runtime needed to use them. `gh` and `codex` materialize their credentials on
demand for the target process. The clean-space Nushell Codex wrapper treats the
canonical `CODEX_HOME=$HOME/.codex` exported by Codex Desktop's SSH launcher as
the default home, so the remote app server follows the same sealed-auth path as
an interactive guest shell. Tailscale materializes its OAuth client secret
into `/run` long enough for the NixOS `tailscaled-autoconnect` path to bring
the guest up as a tagged node, then clears the plaintext secret from `/run`.
When sealed GitHub auth is present,
scrubs also writes the Git credential helper configuration for
`https://github.com` and `https://gist.github.com` so ordinary HTTPS Git
operations flow through the scrubs `gh` wrapper rather than depending on
`gh auth setup-git`.

If you need multiple host-side clean auth contexts, scrubs now supports a
selected clean auth profile at bootstrap time. The model is:

- keep the simple single-profile path on the unsuffixed setting names
- default the selected profile to `personal`
- optionally pick a different profile with `SCRUBS_CLEAN_AUTH_PROFILE=<name>`
  or `just bootstrap <instance> <profile>`
- leave Tailscale enabled by default, or append `tailscale-disabled` as the
  final bootstrap argument for disposable test guests that should stay off the
  tailnet
- define profile-specific overrides by appending `__<PROFILE>` to the base
  setting name for settings that actually vary by profile, where `<PROFILE>` is
  the uppercased profile label with non-alphanumeric runs converted to `_`
- keep Tailscale global across profiles on the unsuffixed settings and Keychain
  service

For example, a personal/work GitHub split can look like:

```sh
SCRUBS_CLEAN_AUTH_PROFILE=personal
SCRUBS_GH_TOKEN_KEYCHAIN_SERVICE__PERSONAL=scrubs-gh-token-personal
SCRUBS_GH_TOKEN_KEYCHAIN_ACCOUNT__PERSONAL=github.com
SCRUBS_GH_TOKEN_KEYCHAIN_SERVICE__WORK=scrubs-gh-token-work
SCRUBS_GH_TOKEN_KEYCHAIN_ACCOUNT__WORK=github.com
SCRUBS_TAILSCALE_OAUTH_SECRET_KEYCHAIN_SERVICE=scrubs-tailscale-oauth-secret
SCRUBS_TAILSCALE_OAUTH_SECRET_KEYCHAIN_ACCOUNT=tailscale
SCRUBS_TAILSCALE_TAGS=tag:scrubs
SCRUBS_TAILSCALE_PREAUTHORIZED=true
SCRUBS_TAILSCALE_EPHEMERAL=false
SCRUBS_CODEX_AUTH_JSON_PATH=~/.codex/auth.json
```

That keeps one shared Tailscale secret and one shared Codex bundle on the
unsuffixed keys while letting GitHub switch cleanly between personal and work
tokens. The same suffixing model can be used for other truly profile-specific
clean-auth settings later.

The intended host-side flow is:

```sh
just scrubs-auth-set-gh
just scrubs-auth-set-gh work
just scrubs-auth-set-tailscale
codex login
claude setup-token
just scrubs-auth-set-claude
just scrubs-auth-status
```

With no profile argument, `just scrubs-auth-status` reports `personal` and
`work` by default, then adds any extra GitHub auth profiles it can discover
from `vms/settings.env`. You can still narrow it to one profile with
`just scrubs-auth-status work`. The status command reports one global
Tailscale secret line and also checks the legacy `scrubs-tailscale-auth-key`
entry plus older `personal`-scoped Tailscale entries during migration.

GitHub uses the macOS Keychain entry:

- service `scrubs-gh-token-personal`, account `github.com` for the default
  `personal` profile
- service `scrubs-gh-token-work`, account `github.com` for a `work` profile

Tailscale uses the macOS Keychain entry:

- service `scrubs-tailscale-oauth-secret`, account `tailscale`

Claude Code uses the macOS Keychain entry:

- service `scrubs-claude-oauth-token-personal`, account `claude.ai` for the
  default `personal` profile, and likewise `scrubs-claude-oauth-token-work`
- `SCRUBS_CLAUDE_OAUTH_TOKEN_KEYCHAIN_SERVICE` /
  `SCRUBS_CLAUDE_OAUTH_TOKEN_KEYCHAIN_ACCOUNT` (with optional `__<PROFILE>`
  suffixes) override that convention

Codex uses the host ChatGPT auth bundle at:

- `SCRUBS_CODEX_AUTH_JSON_PATH` if set
- otherwise `~/.codex/auth.json`

The helper recipes keep the GitHub account label fixed at `github.com`, so the
only knob you normally need is the profile name. The Tailscale helper recipes
keep the account label fixed at `tailscale` and use one shared host secret;
use an OAuth client secret with the `auth_keys` scope and a server tag such as
`tag:scrubs`. For Codex, make sure the host auth bundle exists by logging in
on the host first.

For multiple GitHub profiles, the helper recipes derive the service name from
the profile so the CLI shape matches bootstrap:

```sh
just scrubs-auth-set-gh personal
just scrubs-auth-set-gh work
just scrubs-auth-set-tailscale
just scrubs-auth-status
just scrubs-auth-status work
just scrubs-auth-delete-gh personal
just scrubs-auth-delete-tailscale
```

Bootstrap selection precedence is:

1. `--clean-auth-profile` or `just bootstrap <instance> <profile>` on the
   current bootstrap command
2. `SCRUBS_CLEAN_AUTH_PROFILE` from the environment or `vms/settings.env`
3. the built-in default profile name `personal`

So the common paths are:

```sh
just bootstrap scrubs-dev
just bootstrap sec-lab work
just bootstrap sec-lab work security-testing /absolute/path/to/nixos.qcow2
just bootstrap sec-lab work security-testing /absolute/path/to/nixos.qcow2 tailscale-disabled
```

For rotation or cleanup:

```sh
just scrubs-auth-delete-gh
just scrubs-auth-delete-tailscale
just scrubs-auth-delete-claude
just scrubs-auth-delete-codex
```

`just scrubs-auth-delete-codex` is advisory and reminds you to run
`codex logout` on the host, because the host-side ChatGPT login bundle is the
source of truth.

Within the guest, scrubs now treats Codex state in two classes:

- durable guest-local Codex state lives in `~/.codex/`, including chat and
  session history such as `history.jsonl`, `session_index.jsonl`, `sessions/`,
  and the local SQLite state files
- ephemeral clean auth lives only in the tmpfs runtime file materialized by the
  scrubs Nushell wrapper, with `~/.codex/auth.json` maintained as a symlink to
  that runtime file while Codex is launched through the clean wrapper

An explicit canonical `CODEX_HOME=$HOME/.codex` remains on this sealed-auth
path. A genuinely custom `CODEX_HOME`, `OPENAI_API_KEY`, or
`CODEX_ACCESS_TOKEN` bypasses the guest's default sealed ChatGPT auth instead.

This preserves guest-local conversation state across `just bootstrap
<instance>` while keeping the ChatGPT auth bundle out of the durable guest
Codex home. Existing guests using the older tmpfs-backed `CODEX_HOME` layout
are migrated automatically the next time the scrubs `codex` wrapper launches:
the wrapper copies forward non-secret state from the legacy runtime home into
the durable `~/.codex` directory and continues to source auth from the sealed
runtime path.

## Claude Code

Clean space also ships `claude` from the pinned `nixpkgs-unstable` input,
admitted through a narrow unfree allowance for that one package. The nixpkgs
build disables Claude Code's self-updater, so upgrades arrive through the
normal nixpkgs digest bumps.

Claude Code auth follows the `gh` pattern rather than copying the host login.
The host login lives in the macOS Keychain and rotates its refresh token, so a
copy in a guest would race the host and revoke one side. Instead, run
`claude setup-token` on the host and store the resulting long-lived token with
`just scrubs-auth-set-claude [profile]`. Bootstrap seals it into
`~/.local/share/scrubs/clean-auth/claude-oauth-token.enc`, and the
`~/.local/bin/claude` wrapper decrypts it per launch and execs the real binary
with `CLAUDE_CODE_OAUTH_TOKEN`. The token never lands unsealed on disk.

Claude Code already drops `CLAUDE_CODE_OAUTH_TOKEN` from the commands its Bash
tool runs. The wrapper also enables `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`
unless you set it yourself, as defense in depth for other credentials and
launched processes, and dirty tools are additionally started with a cleared
environment by the scrubs sandbox.

Long-lived tokens are inference-only, so features such as Remote Control
need a full login. Run `claude auth login` in the guest when you need them:
the wrapper defers to `~/.claude/.credentials.json` whenever it exists, as it
does to an explicit `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, or
`ANTHROPIC_AUTH_TOKEN`. `claude auth logout` returns to the sealed token.

Durable Claude Code state stays in `~/.claude/` and `~/.claude.json`, which
bootstrap preserves across re-runs. Dirty space runs under a synthetic home,
so it can see neither those paths nor the `claude` binary, and `claude` is a
reserved clean command for local-node launchers.

## Browser Automation For Codex

Every scrubs guest configures a required `playwright` STDIO MCP server in the
durable user-level `~/.codex/config.toml`. Codex requests remote executor
placement for the server, so a worker-side Codex environment starts the MCP
process in the guest rather than on the controlling desktop. The server and
its compatible Chromium revision come from the guest's pinned nixpkgs lock;
there are no runtime npm or browser downloads.

The server's tools are pre-approved in Codex. This is necessary for unattended
tasks because Playwright annotates navigation and interaction as side-effecting,
while non-interactive Codex tasks use an approval policy that cannot prompt a
user. The pre-approval is limited to this isolated, credential-free browser;
it does not relax shell, filesystem, or other MCP approvals.

The configured command is `codex-playwright-mcp`. It launches Playwright
headlessly with isolated browser state and Chromium's sandbox enabled. A
second bubblewrap boundary gives the MCP server and browser a synthetic home,
private `/tmp` and `/dev/shm`, the current project worktree, a narrow Nix-store
runtime closure, and no view of `~/.codex`, `~/.ssh`, or the scrubs clean-auth
surface. The wrapper deliberately does not unshare the network namespace, so a
browser task can reach a dirty-space development server through guest-local
addresses such as `http://127.0.0.1:4321` without exposing clean credentials
to the browser process.

Use `codex mcp get playwright` in the guest to inspect the configuration, or
`/mcp` in a fresh Codex task to confirm that the server connected. The MCP
exposes accessibility snapshots, navigation, clicking and typing,
screenshots, console messages, and network requests.

## Direct Mobile Access

If a Tailscale OAuth client secret is configured for the selected clean auth
profile,
bootstrap now enables guest-side Tailscale from NixOS on every guest. The
recommended path is to create an OAuth client with the `auth_keys` scope and a
guest tag such as `tag:scrubs`, then store that OAuth client secret on the
host with `just scrubs-auth-set-tailscale`. The guest keeps its existing
Lima-local SSH path for host workflows, but it also joins your tailnet
automatically on first boot as a tagged node and enables Tailscale SSH.

The node name is derived from the Lima instance name, so a guest bootstrapped
as `wayforge` will register a Tailscale hostname derived from `wayforge`.
Scrubs also sets `--accept-dns=false` on the guest Tailscale client so the
tailnet does not silently replace the guest's existing DNS defaults. By
default, scrubs requests `preauthorized=true` and `ephemeral=false`; if your
tailnet policy wants different behavior, override
`SCRUBS_TAILSCALE_PREAUTHORIZED` or `SCRUBS_TAILSCALE_EPHEMERAL`.
If you are bootstrapping a disposable test guest and do not want tailnet
enrollment at all, append `tailscale-disabled` as the final `just bootstrap`
argument for that run.

The intended setup flow is:

1. create or choose a guest tag such as `tag:scrubs` in your tailnet policy
2. create a Tailscale OAuth client with the `auth_keys` scope for that tag
3. store the OAuth client secret on the host with `just scrubs-auth-set-tailscale`
4. bootstrap or re-bootstrap the guest with `just bootstrap <instance>`
5. confirm the guest joined the tailnet with `limactl shell <instance> -- tailscale status`
6. connect from your phone over Tailscale SSH using the guest's tailnet name

For the exact click-by-click walkthrough, including the current Tailscale UI
labels (`Description`, `Keys -> Auth Keys -> Write`) and the common
troubleshooting path for a guest that initially shows `Logged out.`, use
[tailscale-direct-guest-access.md](/Users/jem/dotfiles/vms/docs/tailscale-direct-guest-access.md).

Some mobile SSH clients do not accept Tailscale SSH's no-auth flow directly.
When that happens, use the username suffix `+password` and enter any password.
That compatibility path does not require enabling a real guest password.

A minimal policy shape for tagged scrubs guests looks like:

```json
{
  "tagOwners": {
    "tag:scrubs": ["you@example.com"]
  },
  "grants": [
    {
      "src": ["user:you@example.com"],
      "dst": ["tag:scrubs"],
      "ip": ["*"]
    }
  ],
  "ssh": [
    {
      "action": "accept",
      "src": ["user:you@example.com"],
      "dst": ["tag:scrubs"],
      "users": ["jem"]
    }
  ]
}
```

Prefer explicit host usernames such as `jem` on tagged guests instead of
`autogroup:nonroot`, because Tailscale SSH treats `autogroup:nonroot` broadly
once the destination is no longer `autogroup:self`.

The default local convention for active base images is:

- [`vms/images`](/Users/jem/dotfiles/vms/images) for living local images
- `~/Library/Mobile Documents/com~apple~CloudDocs/scrubs/base-images/` for the iCloud mirror

The helper scripts are:

```sh
just sync-base-image-to-icloud
just sync-base-image-from-icloud
```

Both overwrite by name on the destination side. The intended pattern is:

1. export or refresh locally into `vms/images/`
2. validate the image locally
3. mirror it to iCloud by name

If you want to specify a different image name:

```sh
just sync-base-image-to-icloud scrubs.qcow2
just sync-base-image-from-icloud scrubs.qcow2
```

## Asset Retention

The repo should carry provenance for important binary assets without becoming
the binary store itself.

Retention principles:

- keep provenance in Git
- keep large binaries out of Git
- prefer reproducible upstream inputs where possible
- back up manually produced artifacts at least twice

For the seed ISO:

- treat NixOS release infrastructure as the canonical source
- keep only a local convenience cache in `~/Library/Caches/scrubs`
- keep resolved release URL and SHA-256 sidecars, not the ISO itself, in mind
  as the provenance story

`just download-latest-iso` writes the ISO plus `*.source-url` and `*.sha256`
sidecars into the local cache so the seed input is understandable without
committing a large installer artifact into the repo.

For the base qcow2:

- do not commit it to Git
- do not treat Git LFS as the primary storage plan
- keep one active local copy in [`vms/images`](/Users/jem/dotfiles/vms/images)
- keep at least one mirrored backup outside the repo

The default storage model is:

- working copy in [`vms/images`](/Users/jem/dotfiles/vms/images)
- named mirror in `~/Library/Mobile Documents/com~apple~CloudDocs/scrubs/base-images/`
- optional second backup in any durable store you already trust

Good file naming keeps the artifact story append-only and rollback-friendly:

```text
nixos-base-aarch64-2026-05-15.qcow2
nixos-base-aarch64-2026-05-15-kernel7.qcow2
```

If the seed ISO is lost, redownload it and recompute the checksum. If the
working base qcow2 is lost, restore it from backup or rebuild it from the seed
path in this repo.

## Boot a Guest

```sh
just bootstrap /absolute/path/to/nixos.qcow2
```

By default this creates a `scrubs-dev` Lima instance and uses your current macOS
username as the guest username. It defaults to `SCRUBS_VM_TYPE=vz` and
`SCRUBS_ARCH=aarch64`, so if your base image is `x86_64` you need to say so
explicitly.

You can override those with environment variables:

```sh
SCRUBS_VM_TYPE=qemu \
SCRUBS_ARCH=x86_64 \
SCRUBS_GUEST_USER=jem \
SCRUBS_BOOTSTRAP_USER=jem \
just bootstrap /absolute/path/to/nixos.qcow2 my-project
```

After bootstrap finishes:

- `limactl shell my-project`
- or `just vm-shell my-project`
- or SSH using the pattern from [`ssh_config.example`](./ssh_config.example)
- or, when Tailscale auth is configured, Tailscale SSH to the guest's tailnet
  hostname from another device

The guest keeps a POSIX login shell for compatibility with Lima and bootstrap
tools. `nu` is still installed; start it manually after login when you want it.

## Security Defaults

- no host home-directory mount
- no SSH agent forwarding
- no browser or password-manager state in the guest
- no dependency on host-global Nix builder state
- no assumption that the repo itself ships Nix

## Patch Model

`scrubs` guests are intentionally not self-updating pets.

The practical model is:

- the base image is a versioned artifact you refresh on purpose
- per-project guests are snapshots of that artifact plus repo-specific work
- running guests stay where they are until you explicitly rebuild or recreate
  them

That means critical Linux or NixOS fixes are not applied automatically just
because upstream published them.

Host-side Lima template fixes are a little different: `just bootstrap
<instance>` now refreshes the instance's
`~/.lima/<instance>/lima.yaml` from the current scrubs template before it
starts an existing guest. That lets compatibility fixes in the Lima-side
bootstrapping flow roll forward without deleting and recreating the guest.

To pick up those fixes:

1. bump the `scrubs` flake inputs or guest configuration in this repo
2. build a refreshed base image with `just refresh-base-image`
3. recreate project guests from the refreshed image, or run `nixos-rebuild`
   inside any long-lived guest you want to patch in place

So: no, the guests do not have to be frozen in time, but updates are explicit
and artifact-driven rather than background-managed.

## Bootstrap Caveats

The current bootstrap path still intentionally carries a few compatibility
choices that are worth preserving until a fresh seed image proves they are no
longer needed.

Keep for now:

- `services.cloud-init.enable = true` in [modules/clean-base.nix](/Users/jem/dotfiles/vms/modules/clean-base.nix)
- the clean-side `/bin/cat` compatibility link in [modules/clean-base.nix](/Users/jem/dotfiles/vms/modules/clean-base.nix): Codex Desktop streams remote file previews through this absolute path; dirty space retains its own helper directory
- `services.envfs.enable` plus the `/bin/bash` fallback in [seed/base.nix](/Users/jem/dotfiles/vms/seed/base.nix)
- `user.shell = "/bin/sh"` in [lima.yaml](/Users/jem/dotfiles/vms/lima.yaml)
- the `mode: boot` unlock provision in [lima.yaml](/Users/jem/dotfiles/vms/lima.yaml)

Do not reintroduce:

- old `services.cloud-init.config` module-list overrides in [seed/base.nix](/Users/jem/dotfiles/vms/seed/base.nix)

Those overrides accidentally disabled Lima's `bootcmd`, which blocked the
pre-SSH unlock path entirely.

Once a fresh seed image gives one clean `just bootstrap` run, the cleanup order
should be:

1. confirm SSH, payload copy, and `nixos-rebuild` are all stable
2. decide whether to keep Lima-created users or move to `user: false`
3. remove the unlock-script workaround if the seed owns the bootstrap user
4. reassess `UsePAM = false` in [seed/base.nix](/Users/jem/dotfiles/vms/seed/base.nix)

## Validation Baseline

The default validation pass for scrubs guest changes should now be treated as
a small regression plan rather than a single idempotence smoke check.

The core questions are:

1. can a fresh guest bootstrap cleanly
2. can the same guest survive a repeat bootstrap without losing operator access
3. do clean-space auth paths still work without interactive login ceremony
4. does dirty space remain unable to discover or invoke the clean auth surface
5. does ordinary HTTPS Git still work through the scrubs-owned `gh` helper path

The intended operator process for future feature work is:

1. treat the standard test guest as disposable and local-first
2. prefer the existing Lima-local access paths such as `limactl shell <instance>`
   and the host-local SSH bootstrap path during ordinary regression testing
3. do not provision guest-side Tailscale as part of the default testing
   procedure unless Tailscale behavior is itself part of what is being tested
4. when a feature does need Tailscale coverage, treat that as an explicit
   additional validation track rather than the baseline every feature must run

This keeps short-lived test guests from accumulating stale tailnet nodes and
helps preserve a clear distinction between the ordinary scrubs regression path
and tests that intentionally exercise direct tailnet enrollment.

For any new or materially changed guest flow, the baseline pass is:

1. create a fresh throwaway guest
2. confirm `limactl shell <instance>` opens an interactive shell
3. confirm clean-space `gh`, Codex, and Claude Code auth are usable without
   interactive login, including the desktop SSH-style
   `CODEX_HOME=$HOME/.codex` launch path
4. create a simple Codex continuity marker, for example with `codex exec`, and
   confirm the resulting guest-local session or history artifact appears under
   `~/.codex`
5. confirm dirty-space probes cannot discover `clean-auth`, `gh`, or `codex`
6. confirm `codex mcp get playwright` reports the worker-side Playwright MCP
7. confirm the browser can reach a dirty-space development server through
   `http://127.0.0.1:<port>` and can capture a snapshot and screenshot
8. confirm `git credential fill` succeeds for `github.com` through the scrubs helper path
9. confirm an HTTPS read operation such as `git ls-remote` succeeds
10. confirm a non-destructive push-shaped probe such as `git push --dry-run` succeeds when the configured token should allow it
11. run `just bootstrap <instance>` again on that same guest
12. confirm `limactl shell <instance>` still opens an interactive shell
13. confirm the prior Codex continuity marker is still present in the durable
    `~/.codex` state after re-bootstrap
14. from inside a guest project workspace, confirm happy-path Linux runtime
    probes such as `nu -c 'print ok'`, `node -v`, `ni --version`, and
    `rg --version` still work through the scrubs runtime path

The canonical encoded baseline now lives in
[`validate.nu`](/Users/jem/dotfiles/vms/validate.nu), with the standard
maintainer-facing wrapper:

```sh
SCRUBS_VALIDATE_INSTANCE_NAME=scrubs-validate-0007 \
SCRUBS_VALIDATE_SOURCE_IMAGE=./vms/images/scrubs.qcow2 \
SCRUBS_VALIDATE_RECREATE=true \
just scrubs-validate
```

For bootstrap race and stale-instance recovery work, the parallel companion now
lives in
[`validate-parallel.nu`](/Users/jem/dotfiles/vms/validate-parallel.nu). Its
default representative batch covers one plain guest plus the `moview` and
`systemd-ts` shims, and it checks three things that mattered in the July 2026
incident: parallel bootstrap completion, distinct `sshLocalPort` listeners, and
post-bootstrap `CURRENT` health from `audit-instances.nu`.

```sh
SCRUBS_VALIDATE_PARALLEL_PREFIX=scrubs-validate-parallel-0007 \
SCRUBS_VALIDATE_PARALLEL_SOURCE_IMAGE=./vms/images/scrubs.qcow2 \
SCRUBS_VALIDATE_PARALLEL_RECREATE=true \
just scrubs-validate-parallel
```

Run that parallel path on the host, not inside a restricted sandbox.
[`audit-instances.nu`](/Users/jem/dotfiles/vms/audit-instances.nu) is the
authoritative host-side health check, and in-sandbox runs can misreport healthy
guests as unreachable.

Important assumptions for that runner:

- use a disposable guest name; reruns on the same name require `recreate=true`
  and should be reserved for disposable validation guests only
- the runner is intentionally live-secret coverage only; it expects bootstrap
  to seal real host `gh` and Codex auth, and it fails fast if
  `gh-token.enc` or `codex-auth.json.enc` are missing because a dummy-secret
  mode would not validate the real clean wrapper or Git helper path
- the default path uses `tailscale-disabled`; Tailscale checks remain an
  explicit extra validation track rather than part of the baseline every
  change must run
- guest-local automation is non-destructive to GitHub itself: it creates or
  overwrites `~/scrubs-validation-lab` and
  `~/.codex/scrubs-validation/*` inside the disposable guest, and the Git
  write-shaped probe uses `git push --dry-run`
- read-only auth profiles can keep the rest of the plan while skipping the
  write-shaped Git probe with `skip_git_push_dry_run=true`

The lightweight `try-*` shims remain useful as module fixtures rather than
replacing the baseline harness. When a change touches one of those module
compositions, rerun the same validation path with
`SCRUBS_VALIDATE_SHIM_NAME=try-docker`,
`SCRUBS_VALIDATE_SHIM_NAME=try-postgres`, and similar fixture names.
The default unshimmed disposable guest remains the canonical regression
starting point.

Add the following only when the specific feature or regression under test
depends on guest-side Tailscale:

1. bootstrap the guest through the explicit Tailscale-enabled path for that test
2. confirm `tailscale status` reports the guest as running
3. confirm `tailscale set --ssh` state is active if Tailscale SSH is part of
   the intended behavior
4. clean up the tailnet node afterward if the test intentionally created a
   disposable enrolled guest

This does not replace workload-specific validation, but it is the default
guardrail for scrubs changes. A guest that cannot survive re-bootstrap without
locking out `limactl shell`, or that silently regresses its clean auth or Git
boundaries, is not healthy enough to treat as upgradable in place.

GitHub-hosted Actions can cover only the static surface of this plan. Ordinary
hosted runners should stick to formatting plus
`just scrubs-validation-static` and
`just scrubs-validation-parallel-static`, while the real
`just scrubs-validate` and `just scrubs-validate-parallel` paths belong on a
local or self-hosted Apple Silicon `vz` machine because
GitHub-hosted macOS arm64 runners do not support the nested virtualization
story needed for the full scrubs runtime path.

## Troubleshooting

If Lima stalls before SSH comes up, check the serial log:

```sh
tail -n 120 ~/.lima/scrubs-dev/serial.log
```

If you see `Image type X64 can't be loaded on AARCH64 UEFI system`, your base
image architecture and `SCRUBS_ARCH` do not match. Use an `aarch64` image or set
`SCRUBS_ARCH=x86_64`.

If the guest boots but Lima keeps reporting `Permission denied (publickey)`,
delete and recreate the instance after updating the template metadata:

```sh
limactl delete scrubs-dev
just bootstrap /absolute/path/to/nixos.qcow2
```

That failure can come from Lima's generated cloud-init locking the bootstrap
user account. The template includes a cloud-init per-instance script that waits
for the bootstrap user to exist, replaces the locked password with a random
one, and then lets SSH public-key login succeed while password authentication
remains disabled.

If SSH comes up but `limactl start` still stalls on readiness checks like
`/mnt/lima-cidata/param.env` or `/run/lima-ssh-ready`, the exported base image
probably lost `cloud-init` support or carried stale cloud-init instance state.
The `scrubs-base` guest config now keeps `cloud-init` enabled, and
`export-seed-image.nu` now runs Nix garbage collection, clears cloud-init
instance state, and trims free space before conversion so fresh clones
reprocess Lima's NoCloud `cidata` on first boot without carrying unnecessary
store bloat into the exported image.

## Notes

[SEED-INSTALL-CHECKLIST.md](/Users/jem/dotfiles/vms/docs/SEED-INSTALL-CHECKLIST.md)
is the exact manual runbook for the live installer path. Treat this README as
the canonical operator guide and the checklist as the precise recovery or
factory-bootstrap procedure.

## Next Layer

The next step after this base flow is a small per-project extension mechanism,
so a repo can ask for extra packages or helper setup without owning the entire
machine definition.

That now exists as a small per-project shim directory, with an optional
shim-name override:

- if [`vms/projects`](/Users/jem/dotfiles/vms/projects) contains a directory
  named `<instance-name>`, `just bootstrap ... <instance-name>` uses that
  directory as the shim bundle
- if you want a public, non-project-specific shim name, pass
  `shim_name=<shim-name>` to `just bootstrap` or `--shim-name <shim-name>` to
  [`bootstrap.nu`](/Users/jem/dotfiles/vms/bootstrap.nu); that resolves
  `vms/projects/<shim-name>/` instead
- `guest.nix` is copied into the guest payload as `modules/project-shim.nix`
- optional `lima.yaml` currently supports a `portForwards` list for that VM
  only; a project entry replaces a default entry with the same guest port and
  protocol, while other entries are appended
- optional `sandbox-policy.nuon` is now the preferred dirty-space sandbox
  override; it replaces the guest-wide policy artifact for helper commands,
  copied files, mounted system facts, writable directories, and proc handling
- scrubs renders that `.nuon` policy into `sandbox-definition.sh` inside the
  guest so the current shell launcher can keep consuming a stable generated
  artifact
- legacy `sandbox-definition.sh` shim overrides are no longer supported; port
  any remaining policy customizations into `sandbox-policy.nuon`

This keeps project-specific accommodations in version control without baking
them into the reusable base image.

One ready-made shim is [`security-testing`](/Users/jem/dotfiles/vms/projects/security-testing).
It bootstraps:

- `linpeas`
- `trufflehog`
- Atomic Red Team under `/opt/security/atomic-red-team`

Bootstrap a fresh lab VM with it like this:

```sh
just bootstrap sec-lab security-testing /absolute/path/to/nixos.qcow2
```

Or explicitly by shim name if you want a different instance name:

```sh
just bootstrap sec-lab shim_name=security-testing source_image=/absolute/path/to/nixos.qcow2
```

To keep a disposable test guest off Tailscale while still using the standard
bootstrap flow, append `tailscale-disabled` as the last argument:

```sh
just bootstrap sec-lab work security-testing /absolute/path/to/nixos.qcow2 tailscale-disabled
```

Inside the guest:

- run `linpeas`
- run `trufflehog`
- run `atomic-red-team` to print the repo path or `atomic-red-team ls atomics`
- inspect tests with `atomic-red-team-path`
- refresh the downloaded tool payloads with `atomic-red-team-update`
