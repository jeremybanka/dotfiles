#!/bin/sh
# Called from validate.nu in the disposable validation lab after mise install.
set -eu
test -d .git
systemctl is-active --quiet scrubs-workspaces.timer
scrubs policy work | grep -Fq 'scrubs work new'
cmp /etc/claude-code/CLAUDE.md /etc/scrubs/policies/AGENTS.md
grep -Fq 'scrubs work new' /etc/codex/config.toml
grep -Fq 'claude-create' /etc/claude-code/managed-settings.json
preview="$(jq -r .reportOnly /etc/scrubs/workspaces.json)"
if [ "$preview" = true ]; then
  warning="$(SCRUBS_AGENT=codex scrubs work admit "$PWD" 2>&1)"
  printf '%s\n' "$warning" | grep -Fq 'scrubs warning: unmanaged checkout'
elif SCRUBS_AGENT=codex scrubs work admit "$PWD" 2> /dev/null; then
  echo "agent allowed in validation primary" >&2
  exit 1
fi

tree="$(scrubs work new validation)"
base="$(dirname "$tree")"
id="$(basename "$base")"
trap 'scrubs work finish "$id"' EXIT
test "$(readlink ".worktrees/$id")" = "$tree"
git check-ignore -q ".worktrees/$id"
(
  cd "$tree"
  test "$(scrubs work scratch)" = "$base/scratch"
  mise trust .mise.toml
  SCRUBS_AGENT=codex just probe-dirty-boundary
  SCRUBS_AGENT=claude just probe-task-tmp
  test -f "$base/dirty-tmp/scrubs-task-marker"
  test ! -e "$base/tmp/scrubs-task-marker"
  if scrubs work finish "$id" 2> /dev/null; then
    echo "active task was removed" >&2
    exit 1
  fi
)
scrubs work sweep --dry-run
printf 'retain this\n' > "$tree/local-work"
if [ "$preview" = false ] && scrubs work finish "$id" 2> /dev/null; then
  echo "dirty task was removed" >&2
  exit 1
fi
git -C "$tree" add local-work
git -C "$tree" commit -qm 'Exercise local review retention'
tip="$(git -C "$tree" rev-parse HEAD)"
scrubs work finish "$id"
trap - EXIT
if [ "$preview" = true ]; then
  test -d "$tree"
  test -L ".worktrees/$id"
  printf '{"worktree_path":"%s"}\n' "$tree" | scrubs work claude-remove
  test -d "$tree"
  test -L ".worktrees/$id"
  ! git show-ref --verify --quiet "refs/heads/scrubs/$id"
else
  test ! -e "$base"
  test ! -L ".worktrees/$id"
  test "$(git rev-parse "refs/heads/scrubs/$id")" = "$tip"
  scrubs work status | grep -Fq "refs/heads/scrubs/$id"
  scrubs work reviewed "$id"
  test "$(git rev-parse "refs/heads/scrubs/$id")" = "$tip"
fi
test -d .git
