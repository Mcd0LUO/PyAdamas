#!/usr/bin/env python3
"""Offline integration tests: real Git/SQLite/fork; tiny stand-in for expensive gates."""
import concurrent.futures
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest


TRAIN = Path(__file__).resolve().parents[1] / "tools/selfhost_train.py"


class Train(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "build/selfhost-train"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(PYADAMAS_TEST_FILTER="must_not_leak", CHECKALL_CANON_CASE_DIR="wrong")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@localhost")
        (self.root / "tools").mkdir()
        (self.root / ".gitignore").write_text("build/\n")
        (self.root / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.15)\nproject(test NONE)\n"
            "add_custom_target(pyadamas COMMAND ${CMAKE_COMMAND} -E touch pyadamas)\n")
        (self.root / "tools/checkall.sh").write_text("\n".join([
            "set -eu",
            'test -f build/lead/pyadamas',
            'test "$1" = --merge && test "$2" = --base || exit 1',
            'git cat-file -e "$3^{commit}"',
            'test -z "${PYADAMAS_TEST_FILTER:-}${CHECKALL_CANON_CASE_DIR:-}"',
            'if [[ "$*" == *--full* ]]; then test -z "${PYADAMAS_TRAIN_REF_CACHE:-}${PYADAMAS_TRAIN_SPLICE_CACHE:-}"; fi',
            'if [[ -e broken || ( -e left && -e right ) ]]; then exit 1; fi',
            'if [[ -e fallback ]]; then echo "!! WARN：回退 T0（= --quick 集合）"; fi',
            'if [[ -e hang ]]; then sleep 30; fi',
            'echo "args: $*"',
        ]))
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.cli("freeze", "main")

    def git(self, *args):
        return sp.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def cli(self, *args, rc=0, cwd=None):
        p = sp.run([sys.executable, TRAIN, *args], cwd=cwd or self.root, env=self.env,
                   text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
        return p.stdout

    def status(self):
        return json.loads(self.cli("status", "--json"))

    def tip(self, name, file=None):
        self.git("switch", "-q", "-c", name, "main")
        (self.root / (file or name)).write_text(name)
        self.git("add", file or name)
        self.git("commit", "-qm", name)
        tip = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        return tip

    def test_batch_and_exact_tree(self):
        a, b = self.tip("a"), self.tip("b")
        self.cli("submit", a, b, a)
        self.cli("run", "--once")
        status = self.status()
        self.assertEqual(len(status["tickets"]), 2)
        run, = status["runs"]
        self.assertEqual(run["members"], [1, 2])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.cli("verify", "1", a, rc=2)
        self.cli("verify", "1", run["snapshot"])
        self.cli("verify", "1", run["snapshot"], "--full", rc=2)
        self.cli("freeze", b)
        self.cli("verify", "1", run["snapshot"], rc=2)

    def test_freeze_and_dirty(self):
        old = self.tip("old")
        (self.root / "draft").touch()
        self.cli("submit", rc=2)
        self.cli("submit", old)
        self.git("branch", "-f", "old", "main")
        self.cli("freeze", old)
        self.cli("run")
        run, = self.status()["runs"]
        self.assertEqual((run["base"], run["snapshot"]), (self.base, old))

    def test_split_and_combination(self):
        self.cli("submit", self.tip("left"), self.tip("right"))
        self.cli("run", "--split", rc=1)
        r, l, root = self.status()["runs"]
        self.assertEqual([r["state"], l["state"], root["state"]], ["passed", "passed", "failed"])
        self.assertEqual(r["parent"], root["id"])
        self.cli("verify", "1", root["snapshot"], rc=2)

    def test_split_one_bad(self):
        self.cli("submit", self.tip("good"), self.tip("broken"))
        self.cli("run", "--split", rc=1)
        self.assertEqual([t["state"] for t in self.status()["tickets"]], ["failed", "passed"])

    def test_conflict_no_checkout(self):
        self.cli("submit", self.tip("one", "x"), self.tip("two", "x"))
        self.cli("run", rc=1)
        self.assertEqual(self.status()["runs"][0]["state"], "conflict")
        self.assertFalse((self.home / "worker").exists())

    def test_modes_never_coalesce(self):
        self.cli("submit", "HEAD", "--mode", "micro")
        self.cli("submit", "HEAD", "--mode", "full")
        self.cli("run")
        self.assertEqual([r["mode"] for r in self.status()["runs"]], ["full", "micro"])
        self.cli("verify", "1", "HEAD", rc=2)
        self.cli("verify", "2", "HEAD", "--full")

    def test_fast_lane_does_not_recover_gate(self):
        self.cli("submit", "HEAD")
        self.cli("submit", "HEAD", "--mode", "micro")
        with sqlite3.connect(self.home / "queue.db") as db:
            db.execute("UPDATE tickets SET state='running' WHERE mode='merge'")
        db.close()
        with (self.home / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.cli("run", "--lane", "fast")
            self.cli("run", "--lane", "gate", rc=2)
        self.assertEqual([t["state"] for t in self.status()["tickets"]], ["passed", "running"])
        self.assertTrue((self.home / "fast-worker").is_dir())
        self.cli("run", "--lane", "gate")
        self.assertEqual([r["mode"] for r in self.status()["runs"]], ["merge", "micro"])

    def test_concurrent_receipts_worktrees_and_lock(self):
        sibling = self.root / "build/other"
        self.git("worktree", "add", "-q", "--detach", str(sibling), "main")
        with (self.home / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.cli("run", rc=2)
            with concurrent.futures.ThreadPoolExecutor(5) as pool:
                ids = list(pool.map(lambda i: json.loads(self.cli("submit", "HEAD",
                                cwd=sibling if i % 2 else self.root))["id"], range(10)))
            self.assertEqual(set(ids), {1})
        self.cli("run", cwd=sibling)
        self.assertEqual(len(self.status()["runs"]), 1)

    def test_stale_lease(self):
        self.cli("submit", "HEAD")
        with sqlite3.connect(self.home / "queue.db") as db:
            db.execute("UPDATE tickets SET state='running'")
            db.execute("INSERT INTO runs (state,members) VALUES ('running','[1]')")
        db.close()
        self.cli("run")
        self.assertEqual([r["state"] for r in self.status()["runs"]], ["passed", "interrupted"])

    def test_timeout(self):
        self.cli("submit", self.tip("hang"))
        self.cli("run", "--timeout", "1", rc=1)
        self.assertEqual(self.status()["runs"][0]["state"], "error")

    def test_no_silent_fallback(self):
        self.cli("submit", self.tip("fallback"))
        self.cli("run", rc=1)
        self.assertEqual(self.status()["runs"][0]["state"], "error")


if __name__ == "__main__":
    unittest.main()
