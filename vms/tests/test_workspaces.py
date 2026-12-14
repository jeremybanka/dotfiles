"""Real Git repositories in a temporary home. Linux also exercises /proc."""
import contextlib
import fcntl
from functools import partial
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

VMS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VMS / "workspaces"))
import scrubs


class ProcessTests(unittest.TestCase):
    def test_root_owned_session_handles_and_user_permission_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / "self").mkdir()
            (proc / "self/mountinfo").touch()
            session = proc / "123456"
            session.mkdir()
            (session / "cwd").symlink_to("/locked")
            with patch.object(Path, "iterdir", side_effect=PermissionError), \
                    patch.object(Path, "lstat", return_value=SimpleNamespace(st_uid=os.getuid() + 1)):
                self.assertIsNone(scrubs.busy(Path("/task"), proc))
            with patch.object(Path, "iterdir", side_effect=PermissionError):
                self.assertIn("cannot inspect", scrubs.busy(Path("/task"), proc))
            (proc / "self/mountinfo").write_text("1 2 3 / /task/nested rw\n")
            with self.assertRaisesRegex(scrubs.Refused, "nested mount"):
                scrubs.busy(Path("/task"), proc)


class WorkspacesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "a repo"
        self.repo.mkdir()
        self.enterContext(contextlib.chdir(self.repo))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1"))
        self.enterContext(patch.object(scrubs, "GIT", shutil.which("git")))
        self.enterContext(patch.object(scrubs.Workspaces, "free", return_value=32 * scrubs.GIB))
        if sys.platform != "linux":
            self.enterContext(patch.object(scrubs, "busy", return_value=None))
        else:
            # Limit this temporary home's proc inventory to fixture processes.
            # Hosted runners can have unrelated, inaccessible same-uid jobs.
            self.proc = self.home / "proc"
            self.proc.mkdir()
            (self.proc / "self").symlink_to("/proc/self")
            (self.proc / str(os.getpid())).symlink_to("/proc/self")
            self.enterContext(patch.object(scrubs, "busy", partial(scrubs.busy, proc=self.proc)))
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("commit", "-qm", "initial", "--allow-empty")
        (self.repo / ".git/info/exclude").write_text("/.worktrees/\n")
        self.m = scrubs.Workspaces(self.home)
        with self.m.transaction():
            self.tree = self.m.new("issue", self.repo)
        self.base = self.tree.parent
        self.name = self.base.name
        self.link = self.repo / ".worktrees" / self.name
        self.task = self.m.load(self.name)
        self.admin = self.m.paths(self.task)["admin"]

    def git(self, *args):
        return scrubs.git(self.repo, *args)

    def sweep(self, hours, dry=False):
        with patch.object(scrubs.time, "time", return_value=time.time() + hours * scrubs.HOUR):
            self.m.sweep(dry)

    def test_detached_checkout_and_cleanup(self):
        self.assertEqual(self.link.resolve(), self.tree)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertIn("detached", self.git("worktree", "list", "--porcelain"))
        (self.tree / "dirty").write_text("discard")
        (self.base / "scratch/clone").mkdir()
        (self.base / "runtime/profile").mkdir()
        (self.base / "dirty-tmp/link").symlink_to(self.repo)
        scrubs.git(self.tree, "commit", "-qm", "local", "--allow-empty")
        before = self.m.record(self.name).read_bytes()
        self.sweep(25, dry=True)
        self.assertEqual(self.m.record(self.name).read_bytes(), before)
        self.assertTrue(self.tree.is_dir())
        self.sweep(25)
        self.assertFalse(self.base.exists())
        self.assertFalse(self.admin.exists())
        self.assertFalse(self.link.is_symlink())
        self.assertFalse(self.m.record(self.name).exists())
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.git("fsck", "--no-dangling")

    def test_handoff_and_critical_pressure(self):
        self.m.touch(self.task, handoff=True)
        with self.assertRaises(scrubs.Refused):
            self.m.touch(self.task, handoff=True)
        self.sweep(25)
        self.assertTrue(self.tree.exists())
        self.m.free.return_value = 9 * scrubs.GIB
        self.sweep(1)
        self.assertTrue(self.tree.exists())
        with self.assertRaisesRegex(scrubs.Refused, "10 GiB"):
            self.m.new("other", self.repo)
        self.sweep(3)
        self.assertFalse(self.base.exists())

    def test_edit_inside_existing_directory_renews_idle_task(self):
        nested = self.tree / "a/b"
        nested.mkdir(parents=True)
        file = nested / "work"
        file.write_text("updated")
        recent = time.time() + 23 * scrubs.HOUR
        os.utime(file, (recent, recent))
        self.sweep(25)
        self.assertTrue(file.exists())

    def test_commit_of_old_staged_changes_renews_idle_task(self):
        (self.tree / "work").write_text("staged earlier")
        scrubs.git(self.tree, "add", "work")
        old = int(time.time()) - 25 * scrubs.HOUR
        self.task["last"] = old
        self.m.save(self.task)
        for root in (self.base, self.admin):
            for path in (root, *root.rglob("*")):
                os.utime(path, (old, old))
        scrubs.git(self.tree, "commit", "-qm", "new commit")
        self.assertEqual(scrubs.latest_edit(self.base), old)
        self.sweep(0)
        self.assertTrue(self.tree.exists())
        # Check pressure independently of the normal sweep's lease renewal.
        self.m.save(self.task)
        self.m.free.return_value = 9 * scrubs.GIB
        self.sweep(1)
        self.assertTrue(self.tree.exists())
        self.sweep(3)
        self.assertFalse(self.tree.exists())

    def test_pressure_stops_at_target(self):
        other = self.m.new("second", self.repo)
        self.m.free.side_effect = [9 * scrubs.GIB] + [21 * scrubs.GIB] * 4
        self.sweep(4)
        self.assertFalse(self.base.exists())
        self.assertTrue(other.exists())

    def test_other_tasks_and_foreign_trees_survive(self):
        other = self.m.new("issue", self.repo)
        legacy = self.home / "legacy"
        self.git("worktree", "add", "-qd", str(legacy))
        self.m.remove(self.task)
        self.assertTrue(other.exists())
        self.assertTrue(legacy.exists())
        self.assertIn(str(other), self.git("worktree", "list"))
        self.assertTrue(self.repo.exists())

    def test_replaced_link_does_not_choose_removal_target(self):
        self.link.unlink()
        self.link.symlink_to(self.repo)
        self.m.remove(self.task)
        self.assertTrue(self.link.is_symlink())
        self.assertTrue(self.repo.is_dir())

    def test_invalid_ownership_is_never_force_deleted(self):
        self.tree.rename(self.base / "original")
        self.tree.symlink_to(self.repo)
        with self.assertRaises(scrubs.Refused):
            self.m.remove(self.task)
        self.tree.unlink()
        (self.base / "original").rename(self.tree)
        (self.admin / "gitdir").write_text(str(self.repo / ".git"))
        self.sweep(50)
        self.assertTrue(self.tree.exists())
        self.assertTrue(self.repo.exists())
        with self.assertRaises(scrubs.Refused):
            self.m.load("../bad")

    def test_replaced_scratch_and_untrusted_worktree_config(self):
        (self.base / "scratch").rename(self.base / "old")
        (self.base / "scratch").symlink_to(self.repo)
        with self.assertRaises(scrubs.Refused):
            self.m.admit(self.repo, True)
        with self.assertRaises(scrubs.Refused):
            self.m.check(self.task)
        (self.base / "scratch").unlink()
        (self.base / "old").rename(self.base / "scratch")
        self.git("config", "core.hooksPath", str(self.repo))
        with patch.object(scrubs, "git", side_effect=AssertionError("collector invoked Git")):
            self.m.remove(self.task)

    def test_interrupted_removal(self):
        real = shutil.rmtree

        def interrupt(path, **kwargs):
            if path == self.admin.name:
                raise OSError("interrupted")
            real(path, **kwargs)

        with patch.object(scrubs.shutil, "rmtree", interrupt, create=True):
            interrupt.avoids_symlink_attacks = True
            with self.assertRaises(OSError):
                self.m.remove(self.task)
        self.assertFalse(self.base.exists())
        self.assertTrue(self.admin.exists())
        self.sweep(0)
        self.assertFalse(self.admin.exists())

    def test_admission_and_migration(self):
        self.assertIsNone(self.m.admit(self.repo, False))
        with self.assertRaisesRegex(scrubs.Refused, "scrubs work new"):
            self.m.admit(self.repo, True)
        with contextlib.chdir(self.tree):
            self.assertEqual(self.m.admit(self.tree, True), self.base)
        scratch = self.base / "scratch/project"
        scratch.mkdir()
        with contextlib.chdir(scratch):
            self.assertEqual(self.m.admit(scratch, True), self.base)
        legacy = self.home / "legacy"
        self.git("worktree", "add", "-qd", str(legacy))
        with contextlib.chdir(legacy), self.assertRaises(scrubs.Refused):
            self.m.admit(legacy, False)
        self.m.report = True
        self.assertIsNone(self.m.admit(self.repo, True))
        self.sweep(80)
        self.assertTrue(self.tree.exists())

    def test_busy_and_uncertain_skips(self):
        fd = os.open(self.base, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            with self.assertRaisesRegex(scrubs.Refused, "running command"):
                self.m.remove(self.task)
        finally:
            os.close(fd)
        with patch.object(scrubs, "busy", return_value="cannot inspect"):
            self.sweep(26)
        self.assertTrue(self.tree.exists())

    @unittest.skipUnless(sys.platform == "linux", "Linux procfs")
    def test_process_in_tree_and_open_file(self):
        child = subprocess.Popen(["sleep", "45"], cwd=self.tree)
        try:
            (self.proc / str(child.pid)).symlink_to(f"/proc/{child.pid}")
            with self.assertRaisesRegex(scrubs.Refused, "active pid"):
                self.m.remove(self.task)
        finally:
            child.terminate()
            child.wait()
        with (self.tree / "log").open("w") as log:
            child = subprocess.Popen(["sleep", "45"], stdout=log)
            try:
                (self.proc / str(child.pid)).symlink_to(f"/proc/{child.pid}")
                with self.assertRaisesRegex(scrubs.Refused, "active pid"):
                    self.m.remove(self.task)
            finally:
                child.terminate()
                child.wait()
        self.m.remove(self.task)

    def test_policy_and_claude_hooks(self):
        etc = self.home / "etc"
        etc.mkdir()
        (etc / "policies").symlink_to(VMS / "policies")
        (etc / "workspaces.json").write_text('{"user":"fixture","reportOnly":false}')
        user = type("User", (), {"pw_dir": str(self.home), "pw_name": "fixture"})
        self.enterContext(patch.object(scrubs, "ETC", etc))
        self.enterContext(patch.object(scrubs.pwd, "getpwuid", return_value=user))

        def cli(*args, **data):
            with patch.object(sys, "argv", ["scrubs", *args]), \
                    patch.object(sys, "stdin", io.StringIO(json.dumps(data))), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                scrubs.main()
                return out.getvalue().strip()

        self.assertIn("scrubs work new", cli())
        self.assertIn("handoff", cli("policy", "work"))
        self.assertIn(self.name, cli("work", "status"))
        cli("work", "run", self.name, "--", sys.executable, "-c",
            "import os,pathlib; pathlib.Path('result').write_text(os.environ['TMPDIR'])")
        self.assertEqual((self.tree / "result").read_text(), str(self.base / "tmp"))
        path = cli("work", "claude-create", name="test/task", cwd=str(self.repo))
        self.assertTrue(Path(path).exists())
        with self.assertRaises(scrubs.Refused):
            cli("work", "claude-remove", worktree_path=str(self.repo))
        config = etc / "workspaces.json"
        enabled = config.read_text()
        config.write_text(json.dumps(dict(user="fixture", reportOnly=True)))
        before = self.m.record(self.name).read_bytes()
        with contextlib.redirect_stderr(io.StringIO()) as preview:
            cli("work", "finish", self.name)
            cli("work", "claude-remove", worktree_path=path)
        self.assertIn(self.name, preview.getvalue())
        self.assertIn(Path(path).parent.name, preview.getvalue())
        self.assertEqual(self.m.record(self.name).read_bytes(), before)
        self.assertTrue(self.link.resolve(strict=True).samefile(self.tree))
        self.m.check(self.m.current(Path(path)))
        config.write_text(enabled)
        cli("work", "claude-remove", worktree_path=path)
        self.assertFalse(Path(path).exists())
        self.assertTrue(self.tree.exists())
