#!/usr/bin/python3 -I
"""macOS preview. Only explicit task creation can register a workspace."""
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import scrubs

GIB = scrubs.GIB
DAY = 24 * scrubs.HOUR
LABEL = "com.jeremybanka.scrubs-host"
TEMP = Path("/private/tmp")
# Relative to home. Each entry is a single cache or a parent of run directories.
CACHES = {
    "dojo/beluga/.zig-cache": 10,
    "work/hcplatform/apps/ui/.next": 2,
    "work/hcplatform/.turbo": 2,
}
RUNS = {
    **{f"dojo/cs16nd/build/openrig-worktrees/{name}/build": 10
       for name in ("worker1", "worker2", "refinery")},
    **{f"dojo/wayfarer/.worktrees/{name}/artifacts": 5
       for name in ("worker-1", "worker-2", "worker-3", "refinery", "researcher")},
}


def handles():
    # One inventory per invocation. Include working directories and open files.
    data = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-a", "-u", str(os.getuid()), "-Fpn0"],
        capture_output=True, timeout=60, check=True,
    )
    scrubs.require(not data.stderr, "incomplete lsof inventory")
    paths = {}
    for field in data.stdout.split(b"\0"):
        field = field.lstrip(b"\n")
        if field.startswith(b"p"):
            pid = int(field[1:])
        elif field.startswith(b"n/"):
            paths[Path(os.fsdecode(field[1:]))] = pid
    scrubs.require(paths, "empty lsof inventory")
    return paths


class Host(scrubs.Workspaces):
    critical, target = 50 * GIB, 100 * GIB
    minimum = 0  # These are advisory thresholds.
    link_tasks = False
    du = "/usr/bin/du"

    def __init__(self, home):
        super().__init__(home, report=True)
        self.state = home / ".local/state/scrubs-host"
        self.root = home / ".local/share/scrubs-host/tasks"
        self.location = self.root
        self.open_files = None

    def activity(self, path):
        if self.open_files is None:
            self.open_files = handles()
        for item, pid in self.open_files.items():
            if item.is_relative_to(path):
                return f"active pid {pid}"
        return None

    def remove(self, task, dry=False, idle_since=None):
        # Even an explicit finish stays a preview. Never unlink or create refs.
        super().remove(task, dry=True, idle_since=idle_since)
        if not dry:
            print("Preview only. Task retained.", file=sys.stderr)


def measure(path, device, seen):
    """Return allocated bytes, last change and the first reason to hold."""
    stack = [path]
    latest = total = 0
    hold = None
    while stack:
        current = stack.pop()
        st = current.lstat()
        if st.st_dev != device or not stat.S_ISDIR(st.st_mode):
            hold = "mount or link"
            continue
        latest = max(latest, st.st_mtime)
        total += st.st_blocks * 512
        with os.scandir(current) as entries:
            for entry in entries:
                name = entry.name
                if name in (".git", ".hg", ".svn", "PG_VERSION", "pg_wal", ".env",
                            ".keep", ".retain") or name.endswith((".sqlite", ".sqlite3", ".db")):
                    hold = hold or "repository, data or retention marker"
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                else:
                    info = entry.stat(follow_symlinks=False)
                    latest = max(latest, info.st_mtime)
                    if info.st_nlink > 1:
                        hold = hold or "shared files"
                        key = info.st_dev, info.st_ino
                        if key in seen:
                            continue
                        seen.add(key)
                    total += info.st_blocks * 512
                    if not stat.S_ISREG(info.st_mode):
                        hold = hold or "link or special file"
    return total, latest, hold


def temporary_usage(previous, seen):
    """Show growth, without treating any temporary directory as disposable."""
    sizes = []
    incomplete = 0
    device = TEMP.stat().st_dev
    for path in TEMP.iterdir():
        try:
            info = path.lstat()
            if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode):
                continue
            size, _, _ = measure(path, device, seen)
            sizes.append((size, path.name))
        except OSError:
            incomplete += 1
    total = sum(size for size, _ in sizes)
    delta = total - previous.get(str(TEMP), total)
    print(f"{TEMP} user directories {total/GIB:.2f} GiB ({delta/GIB:+.2f} GiB), "
          f"{incomplete} incomplete. Preserve original work.")
    for size, name in sorted(sizes, reverse=True)[:5]:
        if size >= GIB // 10:
            print(f"  temporary {name!r} {size/GIB:.2f} GiB")
    return total


def inventory(manager, previous):
    now = time.time()
    totals = {}
    seen = set()
    for name, budget in {**CACHES, **RUNS}.items():
        root = manager.home / name
        try:
            if not os.path.lexists(root):
                totals[name] = 0
                continue
            device, _ = scrubs.identity(root)
            reasons = {}
            if name in CACHES:
                units = [root]
            else:
                scrubs.require(not any(os.path.lexists(root / marker)
                                       for marker in (".retain", ".git", "PG_VERSION")),
                               "protected artifact root")
                units = sorted(root.iterdir())
            total = 0
            candidates = []
            for unit in units:
                if not unit.is_dir() or unit.is_symlink():
                    reasons[unit] = "loose file or link"
                    total += unit.lstat().st_blocks * 512
                    continue
                size, last, reason = measure(unit, device, seen)
                total += size
                reason = reason or manager.activity(unit)
                if reason:
                    reasons[unit] = reason
                elif now - last >= 7 * DAY:
                    candidates.append((size, unit))
            totals[name] = total
            delta = (total - previous.get(name, total)) / GIB
            flag = "OVER BUDGET" if total > budget * GIB else "within budget"
            print(f"{flag} ~/{name} {total / GIB:.2f}/{budget} GiB "
                  f"({delta:+.2f} GiB), {len(reasons)} held, "
                  f"{len(candidates)} idle 7d ({sum(s for s, _ in candidates)/GIB:.2f} GiB)")
            for size, unit in sorted(candidates, reverse=True)[:5]:
                print(f"  review {unit.name!r} {size/GIB:.2f} GiB")
            for unit, reason in list(reasons.items())[:5]:
                print(f"  hold {unit.name!r} ({reason})")
        except (OSError, scrubs.Refused, subprocess.SubprocessError) as error:
            print(f"hold ~/{name} ({error})")
    try:
        totals[str(TEMP)] = temporary_usage(previous, seen)
    except OSError as error:
        print(f"could not measure {TEMP} ({error})")
    return totals


def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, path)


def report(manager, scheduled=False):
    # Never hold a workspace lease or the task registry while scanning rigs.
    with manager.transaction():
        cache = manager.state / "previous"
        baseline = json.loads(scrubs.pointer(cache)) if cache.exists() else {}
        artifacts = manager.state / "artifacts.txt"
        free = manager.free()
        level = "critical" if free < manager.critical else "warning" if free < manager.target else "OK"
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            print(scrubs.stamp(time.time()), level, "host preview")
            manager.status(False)
            manager.sweep(True)
    # A full inventory touches many files. Monitor free space and workspaces
    # every 15 minutes, refresh the large directory scan every six hours.
    refresh = (not scheduled or not artifacts.is_file() or not cache.is_file()
               or time.time() - artifacts.stat().st_mtime >= 6 * scrubs.HOUR)
    if refresh:
        detail = io.StringIO()
        with contextlib.redirect_stdout(detail):
            print(scrubs.stamp(time.time()), "artifact review only. Check ownership before removal.")
            totals = inventory(manager, baseline)
    with manager.transaction():
        if refresh:
            atomic(cache, json.dumps(totals).encode())
            atomic(artifacts, detail.getvalue().encode())
        log.write(artifacts.read_text())
        atomic(manager.state / "latest.txt", log.getvalue().encode())
    print(log.getvalue(), end="")


def install(home):
    # launchd should never execute a changing repository checkout.
    directory = home / ".local/share/scrubs-host/bin"
    cli = home / ".local/bin/scrubs-host"
    plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
    for parent in (directory, cli.parent, plist.parent):
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        scrubs.identity(parent)
    script = directory / "host.py"
    if os.path.lexists(cli):
        scrubs.require(cli.is_symlink() and os.readlink(cli) == str(script),
                       f"unrelated command at {cli}")
    if os.path.lexists(plist):
        scrubs.require(not plist.is_symlink() and
                       plistlib.loads(plist.read_bytes()).get("Label") == LABEL,
                       f"unrelated LaunchAgent at {plist}")
    for name in ("scrubs.py", "host.md", "host.py"):
        atomic(directory / name, (HERE / name).read_bytes(), 0o700 if name == "host.py" else 0o600)
    if not os.path.lexists(cli):
        cli.symlink_to(script)
    data = dict(Label=LABEL, ProgramArguments=["/usr/bin/python3", "-I", "-B", str(script),
                                                "report", "--scheduled"],
                RunAtLoad=True, StartInterval=900, ProcessType="Background", LowPriorityIO=True)
    atomic(plist, plistlib.dumps(data))
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    def launch(*args, check=True):
        return subprocess.run(["/bin/launchctl", *args], check=check, stdout=subprocess.DEVNULL)
    if launch("print", target, check=False).returncode == 0:
        launch("bootout", target)
    launch("bootstrap", domain, str(plist))
    print(f"Installed {cli} and {plist}")


def main():
    scrubs.require(sys.platform == "darwin" and os.getuid() != 0, "run as your macOS user")
    os.umask(0o077)
    scrubs.GIT = "/usr/bin/git"
    args = scrubs.arguments(host=True)
    manager = Host(Path.home().resolve())
    if args.group == "install":
        install(manager.home)
    elif args.group == "report":
        report(manager, args.scheduled)
    elif args.group == "work":
        return scrubs.run_work(args, manager)
    else:
        print((HERE / "host.md").read_text())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, scrubs.Refused) as exc:
        sys.exit(f"scrubs-host: {exc}")
