"""Exercise host preview with real Git, without installing a timer."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspaces"))
import host
import scrubs


class HostTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        temporary = self.home / "temporary"
        temporary.mkdir()
        temp = patch.object(host, "TEMP", temporary)
        temp.start()
        self.addCleanup(temp.stop)
        self.manager = host.Host(self.home)
        self.manager.open_files = {}
        self.repo = self.home / "my project"
        self.repo.mkdir()
        env = patch.dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1")
        env.start()
        self.addCleanup(env.stop)
        git = patch.object(scrubs, "GIT", shutil.which("git"))
        git.start()
        self.addCleanup(git.stop)
        scrubs.git(self.repo, "init", "-q")
        scrubs.git(self.repo, "config", "user.name", "Test")
        scrubs.git(self.repo, "config", "user.email", "test@example.invalid")
        scrubs.git(self.repo, "commit", "--allow-empty", "-qm", "base")

    def new(self):
        with self.manager.transaction():
            return self.manager.new("demo", self.repo)

    def test_task_report_only_even_under_pressure(self):
        with patch.object(self.manager, "free", return_value=40 * host.GIB):
            tree = self.new()
            self.assertFalse((self.repo / ".worktrees").exists())
            task = self.manager.load(tree.parent.name)
            self.manager.touch(task, handoff=True)
            out = io.StringIO()
            with patch.object(time, "time", return_value=time.time() + 3 * 3600), \
                    contextlib.redirect_stderr(out):
                self.manager.sweep()
            self.assertIn("critical disk pressure", out.getvalue())
            self.manager.remove(task)
            self.assertTrue((tree / ".git").is_file())
            self.assertTrue(self.manager.record(task["id"]).is_file())

    def test_dirty_active_and_history(self):
        tree = self.new()
        task = self.manager.current(tree)
        self.manager.open_files[tree / "server"] = 123
        with self.assertRaises(scrubs.Active):
            self.manager.remove(task)
        self.manager.open_files.clear()
        (tree / "new").touch()
        with self.assertRaisesRegex(scrubs.Refused, "uncommitted"):
            self.manager.remove(task)
        scrubs.git(tree, "add", "new")
        scrubs.git(tree, "commit", "-qm", "work")
        scrubs.git(tree, "switch", "--detach", "HEAD^")
        with self.assertRaisesRegex(scrubs.Refused, "earlier detached"):
            self.manager.remove(task)

    def test_run_review_eligibility_and_holds(self):
        root = self.home / "runs"
        for name in ("old", "active", "nested", "db", "keep", "fresh", "shared"):
            unit = root / name
            unit.mkdir(parents=True)
            (unit / "file").write_text("example")
        (root / "nested/.git").mkdir()
        (root / "db/PG_VERSION").touch()
        (root / "keep/.retain").touch()
        os.link(root / "shared/file", root / "shared/link")
        (root / "outside").symlink_to(self.repo)
        self.manager.open_files[root / "active/file"] = 456
        earlier = time.time() - 8 * host.DAY
        for item in root.rglob("*"):
            if not item.is_symlink() and item.name != "fresh":
                os.utime(item, (earlier, earlier))
        captured = io.StringIO()
        with patch.object(host, "CACHES", {}), patch.object(host, "RUNS", {"runs": 0}), \
                contextlib.redirect_stdout(captured):
            totals = host.inventory(self.manager, {})
        report = captured.getvalue()
        self.assertGreater(totals["runs"], 0)
        self.assertIn("OVER BUDGET", report)
        self.assertIn("1 idle 7d", report)
        self.assertIn("review 'old'", report)
        self.assertTrue((root / "old/file").is_file())

    def test_temporary_growth_without_following_links(self):
        unit = host.TEMP / "render"
        unit.mkdir()
        (unit / "frame").write_bytes(b"x" * 16384)
        (host.TEMP / "elsewhere").symlink_to(self.repo)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            size = host.temporary_usage({str(host.TEMP): host.GIB}, set())
        self.assertGreater(size, 0)
        self.assertEqual(size, host.measure(unit, unit.stat().st_dev, set())[0])
        self.assertIn("-1.00 GiB", out.getvalue())
        self.assertNotIn("review", out.getvalue())

    def test_scheduled_report_reuses_inventory(self):
        with patch.object(host, "inventory", return_value={}) as scan, \
                patch.object(self.manager, "free", return_value=80 * host.GIB), \
                contextlib.redirect_stdout(io.StringIO()):
            host.report(self.manager)
            host.report(self.manager, scheduled=True)
            scan.assert_called_once()
        path = self.manager.state / "latest.txt"
        self.assertIn("warning", path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_handle_parser(self):
        data = subprocess.CompletedProcess([], 0, b"p12\0\nn/tmp/test file\0\n", b"")
        with patch.object(subprocess, "run", return_value=data):
            self.assertEqual(host.handles(), {Path("/tmp/test file"): 12})
        data.stderr = b"unreadable"
        with patch.object(subprocess, "run", return_value=data):
            with self.assertRaises(scrubs.Refused):
                host.handles()
