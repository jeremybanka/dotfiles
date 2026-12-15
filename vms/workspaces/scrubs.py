"""Clean-side Scrubs command. Only records created here confer disposal rights."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time

ETC = Path("/etc/scrubs")
GIT = "/run/current-system/sw/bin/git"
HOUR = 3600
REVIEW = 30 * 24 * HOUR
GIB = 1024**3
CRITICAL, TARGET = 10 * GIB, 20 * GIB
SLUG = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}"
TASK = SLUG + r"-[0-9a-f]{10}"


class Refused(Exception):
    pass


class Active(Refused):
    pass


def require(ok, why):
    if not ok:
        raise Refused(why)


def git(repo, *args):
    # Never let a caller's GIT_DIR / GIT_WORK_TREE redirect registration.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    cmd = [GIT, "-C", repo, "-c", "core.hooksPath=/dev/null",
           "-c", "core.fsmonitor=false", *args]
    result = subprocess.run(cmd, env=env, text=True, capture_output=True)
    require(not result.returncode, result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout.rstrip("\n")


def maintenance_git(directory, *args, **paths):
    # No inherited Git settings, network, external hooks or optional index writes.
    env = dict(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
               GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="", LC_ALL="C",
               TMPDIR=tempfile.gettempdir(), **paths)
    cmd = [GIT, "-C", directory, "-c", "core.hooksPath=/dev/null",
           "-c", "core.fsmonitor=false", *args]
    result = subprocess.run(cmd, env=env, capture_output=True)
    require(not result.returncode and not result.stderr,
            os.fsdecode(result.stderr).strip() or f"cannot verify git {args[0]}")
    return os.fsdecode(result.stdout).rstrip("\n")


def check_clean(p, tip, state):
    tree, admin = p["base"] / "tree", p["admin"]
    require(not any((admin / name).exists() for name in (
        "index.lock", "HEAD.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
        "rebase-merge", "rebase-apply", "sequencer", "BISECT_START", "modules",
    )), "unfinished Git operation or submodule state")
    index = admin / "index"
    require(stat.S_ISREG(index.lstat().st_mode), "invalid Git index")
    # Never run status with the project's config. In particular a configured
    # clean filter could otherwise execute during unattended collection.
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        fmt = "sha256" if len(tip) == 64 else "sha1"
        maintenance_git(tmp, "init", "-q", "--bare", "--template=", f"--object-format={fmt}")
        (Path(tmp) / "HEAD").write_text(tip + "\n")
        paths = dict(GIT_DIR=tmp, GIT_WORK_TREE=str(tree), GIT_INDEX_FILE=str(index),
                     GIT_OBJECT_DIRECTORY=str(p["common"] / "objects"))
        files = maintenance_git(tmp, "ls-files", "-v", "--stage", "-z", **paths)
        require(all(entry.startswith(("H 100", "H 120000")) for entry in files.split("\0")
                    if entry), "submodule, conflict or hidden index entries need review")
        changes = maintenance_git(tmp, "status", "--porcelain=v1", "-z", "--untracked-files=normal",
                                  "--ignore-submodules=all", **paths)
        require(not changes, "uncommitted work preserved, review the checkout before finishing")

    def fail(error):
        raise error

    for root in (tree, p["base"] / "scratch"):
        for path, dirs, files in os.walk(root, onerror=fail):
            if Path(path) != tree:
                require(".git" not in dirs and ".git" not in files,
                        f"nested repository needs review at {path}")


def identity(path):
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode) and path.resolve(strict=True) == path
            and s.st_uid == os.getuid(), f"unsafe directory {path}")
    return [s.st_dev, s.st_ino]


@contextmanager
def directory(path, expected):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        require([s.st_dev, s.st_ino] == expected == identity(path), f"replaced {path}")
        yield fd
    finally:
        os.close(fd)


def pointer(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        require(stat.S_ISREG(s.st_mode) and s.st_size < 8192, f"unsafe pointer {path}")
        return os.fsdecode(f.read(8192)).rstrip("\n")


def deadline(task):
    return max(task["last"] + 24 * HOUR, task.get("handoff", 0))


def stamp(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes")


def expiry(task, report):
    label = "report only, would expire" if report else "expires"
    return f"{label} {stamp(deadline(task))}"


def agent_session():
    if any(os.getenv(k) for k in ("SCRUBS_AGENT", "CODEX_THREAD_ID", "CLAUDECODE")):
        return True
    # Clients can filter environment variables before invoking a shell.
    pid = os.getppid()
    seen = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        proc = Path("/proc") / str(pid)
        try:
            if proc.stat().st_uid != os.getuid():
                break
            exe = os.readlink(proc / "exe")
            if Path(exe).name in ("codex", "claude") or "/.claude/remote/" in exe:
                return True
            pid = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return False


def busy(root, proc=Path("/proc")):
    # A command may have left a server behind after releasing its lease.
    # Only the developer's processes are visible to this unprivileged timer.
    require((proc / "self/mountinfo").is_file(), "Linux procfs required for cleanup")
    for line in (proc / "self/mountinfo").read_text().splitlines():
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))
        require(not mount.is_relative_to(root), f"nested mount {mount}")
    uid = os.getuid()
    for p in proc.glob("[0-9]*"):
        try:
            # sshd-session and sd-pam can have our uid but root-owned
            # procfs handles. Their ordinary child shells are checked below.
            if p.stat().st_uid != uid or (p / "cwd").lstat().st_uid != uid:
                continue
            # Our own lease descriptor references the task. The caller's
            # cwd (including our inherited cwd) must still count.
            links = [p / "cwd"]
            if int(p.name) != os.getpid():
                links.extend((p / "fd").iterdir())
            for link in links:
                try:
                    target = os.readlink(link)
                except FileNotFoundError:
                    continue
                if target.startswith("/") and Path(target).is_relative_to(root):
                    return f"active pid {p.name}"
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            return f"cannot inspect pid {p.name}"
    return None


def latest_edit(base):
    # Directory mtimes miss in-place edits in nested files. Only pay for a
    # recursive walk when the task is otherwise eligible to be discarded.
    def fail(error):
        raise error

    latest = 0
    for path, _, files in os.walk(base, onerror=fail):
        latest = max(latest, os.lstat(path).st_mtime)
        for name in files:
            latest = max(latest, os.lstat(os.path.join(path, name)).st_mtime)
    return min(latest, time.time())


class Workspaces:
    critical, target = CRITICAL, TARGET
    minimum = CRITICAL
    link_tasks = True
    du = "/run/current-system/sw/bin/du"
    location = ETC / "policies"

    def activity(self, path):
        return busy(path)

    def __init__(self, home, report=False):
        self.home = home
        self.root = home / ".worktrees"
        self.state = home / ".local/state/scrubs-work"
        self.report = report

    @contextmanager
    def transaction(self):
        # Short global transaction for registry changes. Running jobs hold a
        # shared lock on the individual task directory, never the registry.
        self.state.mkdir(parents=True, mode=0o700, exist_ok=True)
        identity(self.state)
        fd = os.open(self.state, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def record(self, name):
        require(re.fullmatch(TASK, name), "expected the full task ID from scrubs work status")
        return self.state / (name + ".json")

    def save(self, t, suffix=".json"):
        dest = self.record(t["id"]).with_suffix(suffix)
        tmp = dest.with_suffix("." + secrets.token_hex(6))
        with tmp.open("x") as f:
            json.dump(t, f)
        tmp.replace(dest)

    def load(self, name):
        path = self.record(name)
        require(path.is_file() and not path.is_symlink(), f"unknown task {name}")
        t = json.loads(path.read_text())
        require(t["id"] == name and t["user"] == os.getuid()
                and re.fullmatch(r"tree[0-9]*", t["admin"]), "invalid registration")
        require(isinstance(t["last"], (int, float)) and isinstance(t["repo"], str)
                and isinstance(t["dirs"], dict) and isinstance(t["parts"], dict)
                and isinstance(t.get("handoff", 0), (int, float)), "invalid lease")
        return t

    def paths(self, t):
        repo = Path(t["repo"])
        return {
            "repo": repo, "common": repo / ".git",
            "links": repo / ".worktrees" if self.link_tasks else repo,
            "admins": repo / ".git/worktrees",
            "admin": repo / ".git/worktrees" / t["admin"],
            "root": self.root, "base": self.root / t["id"],
        }

    def check(self, t):
        p = self.paths(t)
        base = p["base"]
        for key, path in p.items():
            if key in ("base", "admin") and t.get("removing") and not os.path.lexists(path):
                continue
            require(identity(path) == t["dirs"][key], f"replaced {path}")
        if t.get("removing"):
            return base
        for part in t["parts"]:
            require(identity(base / part) == t["parts"][part], f"changed task directory {part}")
        gitfile = base / "tree/.git"
        require(pointer(gitfile) == f"gitdir: {p['admin']}" and
                pointer(p["admin"] / "gitdir") == str(gitfile) and
                pointer(p["admin"] / "commondir") == "../..",
                f"Git registration mismatch for {base}")
        return base

    def free(self):
        return shutil.disk_usage(self.home).free

    def new(self, slug, cwd):
        require(re.fullmatch(SLUG, slug), "use a short slug of letters, digits, dots, - or _")
        repo = Path(git(cwd, "rev-parse", "--show-toplevel"))
        identity(repo / ".git")
        require(repo != self.home and not repo.is_relative_to(self.root)
                and "\n" not in str(repo), "start in a primary repository")
        name = slug + "-" + secrets.token_hex(5)
        if self.link_tasks:
            links = repo / ".worktrees"
            links.mkdir(exist_ok=True)
            identity(links)
            require(git(repo, "check-ignore", f".worktrees/{name}"),
                    "guest Git excludes must ignore /.worktrees/")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        identity(self.root)
        self.sweep()
        require(self.free() >= self.minimum, "under 10 GiB available, inspect scrubs work status")
        base = self.root / name
        base.mkdir(mode=0o700)
        tree = base / "tree"
        for part in ("scratch", "tmp", "dirty-tmp", "runtime"):
            (base / part).mkdir()
        try:
            git(repo, "worktree", "add", "--quiet", "--detach", "--", str(tree), "HEAD")
        except Refused:
            # Git normally rolls back a failed checkout. Only drop empty
            # directories we created, never unexpected material.
            for part in ("scratch", "tmp", "dirty-tmp", "runtime"):
                (base / part).rmdir()
            if not any(base.iterdir()):
                base.rmdir()
            raise
        admin = Path(pointer(tree / ".git").removeprefix("gitdir: "))
        require(admin.parent == repo / ".git/worktrees" and re.fullmatch(r"tree[0-9]*", admin.name),
                f"unexpected worktree registration at {admin}")
        t = dict(id=name, user=os.getuid(), repo=str(repo), admin=admin.name, last=time.time())
        t["start"] = pointer(admin / "HEAD")
        t["dirs"] = {k: identity(v) for k, v in self.paths(t).items()}
        t["parts"] = {part: identity(base / part)
                      for part in ("tree", "scratch", "tmp", "dirty-tmp", "runtime")}
        self.check(t)
        self.save(t)
        if self.link_tasks:
            (links / name).symlink_to(tree)
        print(f"{name} {expiry(t, self.report)}, or after 2h idle below {self.critical//GIB} GiB", file=sys.stderr)
        return tree

    def current(self, cwd):
        require(cwd.is_relative_to(self.root) and cwd != self.root, "outside a managed task")
        return self.load(cwd.relative_to(self.root).parts[0])

    def touch(self, t, handoff=False):
        require(not t.get("removing"), "removal in progress")
        base = self.check(t)
        t["last"] = time.time()
        if handoff:
            require("handoff" not in t, "handoff already used")
            t["handoff"] = t["last"] + 72 * HOUR
        self.save(t)
        return base

    def admit(self, project, agent):
        require(project.is_absolute() and project.resolve(strict=True) == project
                and Path.cwd().is_relative_to(project), "invalid project root")
        if project.is_relative_to(self.root):
            t = self.current(project)
            base = self.check(t)
            require(project == base / "tree" or project.is_relative_to(base / "scratch"),
                    "use the managed checkout or a scratch repository")
            return self.touch(t)
        # Keep human primary workflows intact. A detected agent must start in
        # a managed checkout even for an independent clone with a real .git.
        if agent or not (project / ".git").is_dir() or (project / ".git").is_symlink():
            msg = ("unmanaged checkout. From the primary repo run scrubs work new <slug> "
                   "and enter the printed path. See scrubs policy work")
            require(self.report, msg)
            print("scrubs warning: " + msg, file=sys.stderr)
        return None

    def preserve(self, t, p, dry):
        tree = p["base"] / "tree"
        tip = maintenance_git(tree, "rev-parse", "--verify", "HEAD^{commit}")
        check_clean(p, tip, self.state)
        # A task can switch away from an earlier detached line of development.
        history = maintenance_git(tree, "reflog", "show", "--format=%H", "HEAD").splitlines()
        previous = set(history) - {tip}
        if previous:
            orphan = maintenance_git(tree, "rev-list", "-1", *sorted(previous),
                                     "--not", tip, "--branches")
            require(not orphan, f"preserve earlier detached commit {orphan} on a branch first")
        # A remote-tracking ref can disappear at fetch. Require a local branch.
        containing = maintenance_git(p["repo"], "for-each-ref", "--contains", tip,
                                     "--format=%(refname)", "refs/heads", "refs/remotes").splitlines()
        refs = [ref for ref in containing if ref.startswith("refs/heads/")]
        # Cached remote information may suppress a reminder, never substitute
        # for a local branch or authorize a push.
        remind = not refs or (tip != t.get("start") and len(refs) == len(containing))
        ref = refs[0] if refs else "refs/heads/scrubs/" + re.sub(r"\.{2,}", "-", t["id"])
        if dry:
            if remind:
                print(f"would retain {tip} on {ref}", file=sys.stderr)
            return
        if not refs:
            # Atomic create only. Never move an existing branch.
            maintenance_git(p["repo"], "update-ref", "--no-deref", ref, tip, "0" * len(tip))
        maintenance_git(p["repo"], "merge-base", "--is-ancestor", tip, ref)
        require(maintenance_git(tree, "rev-parse", "--verify", "HEAD^{commit}") == tip,
                "HEAD changed during cleanup")
        if not remind:
            return
        review = dict(id=t["id"], repo=t["repo"], ref=ref, tip=tip, due=time.time() + REVIEW)
        self.save(review, ".review")
        print(f"retained {tip} on {ref}, review {stamp(review['due'])}", file=sys.stderr)

    def remove(self, t, dry=False, idle_since=None):
        base = self.check(t)
        p = self.paths(t)
        with ExitStack() as stack:
            if os.path.lexists(base):
                lease = stack.enter_context(directory(base, t["dirs"]["base"]))
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Active("running command")
                reason = self.activity(base)
                if reason and reason.startswith("active pid"):
                    raise Active(reason)
                require(not reason, reason)
                if idle_since is not None and latest_edit(base) > idle_since:
                    raise Active("recent edits")
            if os.path.lexists(p["admin"]):
                reason = self.activity(p["admin"])
                require(not reason, reason)
                # Committing staged work can update only the private Git
                # directory (HEAD, index, reflog), outside the task tree.
                if idle_since is not None and latest_edit(p["admin"]) > idle_since:
                    raise Active("recent Git activity")
            self.check(t)
            if self.report and not dry:
                print(f"report only: preserved {t['id']}", file=sys.stderr)
                return
            if os.path.lexists(base):
                # A failed removal can leave a writable tree behind. Check it
                # again, and stop for inspection if only part of it survived.
                self.check(dict(t, removing=False))
                self.preserve(t, p, dry)
            if dry:
                return
            self.check(dict(t, removing=False) if os.path.lexists(base) else t)
            require(shutil.rmtree.avoids_symlink_attacks, "fd-safe removal unavailable")
            # Persist the intent before the first unlink. Retry an interrupted
            # deletion only for the original inodes, never a reused path.
            t["removing"] = True
            self.save(t)
            for parent, key in (("root", "base"), ("admins", "admin")):
                with directory(p[parent], t["dirs"][parent]) as fd:
                    if os.path.lexists(p[key]):
                        require(identity(p[key]) == t["dirs"][key], "directory changed")
                        shutil.rmtree(p[key].name, dir_fd=fd)
            if self.link_tasks:
                with directory(p["links"], t["dirs"]["links"]) as fd:
                    link = p["links"] / t["id"]
                    if link.is_symlink() and os.readlink(link) == str(base / "tree"):
                        os.unlink(link.name, dir_fd=fd)
            self.record(t["id"]).unlink()

    def entries(self):
        for path in self.state.glob("*.json"):
            try:
                yield self.load(path.stem)
            except (OSError, ValueError, KeyError, TypeError, Refused) as error:
                print(f"skip {path.name}: {error}", file=sys.stderr)

    def sweep(self, dry=False):
        dry = dry or self.report
        now, before = time.time(), self.free()
        pressure = before < self.critical
        for t in sorted(self.entries(), key=lambda item: item["last"]):
            reason = "interrupted removal" if t.get("removing") else "expired"
            if not t.get("removing") and now < deadline(t):
                if not pressure or now < t["last"] + 2 * HOUR:
                    continue
                reason = "critical disk pressure"
            try:
                cutoff = None if t.get("removing") else now - (2 if pressure else 24) * HOUR
                self.remove(t, dry, cutoff)
                print("would remove" if dry else "removed", t["id"], reason, file=sys.stderr)
                if self.free() >= self.target:
                    pressure = False
            except (OSError, Refused, KeyError, TypeError) as error:
                if not dry and isinstance(error, Active):
                    t["last"] = now
                    self.save(t)
                print(f"skip {t['id']}: {error}", file=sys.stderr)
        if before < self.target or self.free() != before:
            print(f"available GiB {before/GIB:.2f} -> {self.free()/GIB:.2f}", file=sys.stderr)

    def status(self, sizes):
        print(f"Scrubs v1 | {self.location} | {self.free()/GIB:.1f} GiB free")
        print(f"24h idle, 72h handoff, 2h idle below {self.critical//GIB} GiB, target {self.target//GIB} GiB")
        print("report only" if self.report else "automatic collection enabled")
        for path in sorted(self.state.glob("*.review")):
            try:
                review = json.loads(pointer(path))
                label = "review due" if time.time() >= review["due"] else "review by"
                print(path.stem, label, stamp(review["due"]), review["repo"],
                      review["ref"], review["tip"])
            except (OSError, ValueError, KeyError, TypeError, Refused) as error:
                print(path.stem, "invalid review", error)
        for t in sorted(self.entries(), key=deadline):
            base = self.root / t["id"]
            try:
                self.check(t)
                info = "removing" if t.get("removing") else expiry(t, self.report)
                if sizes and not t.get("removing"):
                    du = subprocess.run([self.du, "-shx", "--", base],
                                        capture_output=True, text=True)
                    info += " " + (du.stdout.split()[0] if not du.returncode else "size unknown")
                if Path.cwd().is_relative_to(base):
                    info += " (current)"
                print(t["id"], info, t["repo"], base / "tree")
            except (OSError, Refused, KeyError, TypeError) as error:
                print(t["id"], "skipped", error)
        if self.root.is_dir() and not self.root.is_symlink():
            for entry in self.root.iterdir():
                if not (self.state / (entry.name + ".json")).exists():
                    print("unregistered, preserved", entry)


def arguments(host=False):
    parser = argparse.ArgumentParser(prog="scrubs-host" if host else "scrubs")
    groups = parser.add_subparsers(dest="group")
    if host:
        report = groups.add_parser("report", help="preview workspaces and artifact retention")
        report.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)
        groups.add_parser("install", help="install the Mac CLI and preview timer")
    policy = groups.add_parser("policy")
    if not host:
        policy.add_argument("topic", nargs="?", choices=("work", "storage", "sandbox"))
    work = groups.add_parser("work")
    actions = work.add_subparsers(dest="action")
    actions.add_parser("new", help="create a detached task from HEAD").add_argument("slug")
    actions.add_parser("status", help="list tasks and deadlines").add_argument("--sizes", action="store_true")
    actions.add_parser("scratch", help="print this task's scratch directory")
    if not host:
        for action in ("claude-create", "claude-remove"):
            actions.add_parser(action, help="Claude Code hook")
    for action, help_text in (
        ("finish", "release a clean checkout after preserving its commits"),
        ("reviewed", "dismiss a review reminder without deleting any branch"),
        ("resume", "renew the lease and print the checkout path"),
        ("handoff", "extend once for 72 hours"),
        ("run", "run a command in the task under a shared lease"),
    ):
        if host and action == "reviewed":
            continue
        if host and action == "finish":
            help_text = "preview release of a task and preserve it"
        sub = actions.add_parser(action, help=help_text)
        sub.add_argument("id")
        if action == "run":
            sub.add_argument("command", nargs=argparse.REMAINDER)
    sweep = actions.add_parser("sweep", help="preview idle tasks" if host else "expire idle tasks")
    sweep.add_argument("--dry-run", action="store_true")
    if not host:
        actions.add_parser("admit", help="dirty launcher check").add_argument("project", type=Path)
    return parser.parse_args()


def main():
    args = arguments()
    if args.group != "work":
        names = ["AGENTS"]
        if args.group == "policy":
            names = [args.topic] if args.topic else names + ["work", "storage", "sandbox"]
        for name in names:
            print((ETC / "policies" / (name + ".md")).read_text())
        print("Commands: scrubs policy [work|storage|sandbox], scrubs work --help")
        return

    config = json.loads((ETC / "workspaces.json").read_text())
    user = pwd.getpwuid(os.getuid())
    if user.pw_name != config["user"]:
        if args.action == "admit":
            return  # Separate CI/service account.
        raise Refused("only the Scrubs developer account owns workspaces")
    manager = Workspaces(Path(user.pw_dir), config["reportOnly"])
    return run_work(args, manager)


def run_work(args, manager):
    action = args.action
    with manager.transaction():
        if action in (None, "status"):
            manager.status(getattr(args, "sizes", False))
        elif action == "new":
            print(manager.new(args.slug, Path.cwd()))
        elif action == "claude-create":
            data = json.load(sys.stdin)
            slug = re.sub(r"[^a-zA-Z0-9_.-]", "-", data["name"])
            print(manager.new(("claude-" + slug)[:48], Path(data["cwd"])))
        elif action == "claude-remove":
            tree = Path(json.load(sys.stdin)["worktree_path"])
            task = manager.current(tree)
            require(tree == manager.check(task) / "tree", "unexpected Claude checkout")
            manager.remove(task)
        elif action == "admit":
            base = manager.admit(args.project, agent_session())
            if base:
                print(base)
        elif action == "scratch":
            print(manager.touch(manager.current(Path.cwd())) / "scratch")
        elif action == "sweep":
            manager.sweep(args.dry_run)
        elif action == "finish":
            manager.remove(manager.load(args.id))
        elif action == "reviewed":
            manager.record(args.id).with_suffix(".review").unlink()
        else:
            task = manager.load(args.id)
            base = manager.touch(task, action == "handoff")
            if action != "run":
                print(expiry(task, manager.report), file=sys.stderr)
                print(base / "tree")
                return
            require(args.command, "specify a command to run")
            lease = os.open(base, os.O_DIRECTORY | os.O_NOFOLLOW)
            fcntl.flock(lease, fcntl.LOCK_SH)
    if action == "run":
        try:
            env = dict(os.environ, TMPDIR=str(base / "tmp"))
            return subprocess.call(args.command, cwd=base / "tree", env=env)
        finally:
            os.close(lease)
            with manager.transaction():
                manager.touch(manager.load(args.id))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, ValueError, Refused) as error:
        sys.exit(f"scrubs: {error}")
