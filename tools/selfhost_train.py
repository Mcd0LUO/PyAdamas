#!/usr/bin/env python3
"""Single-host validation train. Only tests committed snapshots; never advances a branch."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess as sp
import sys
import time


def git(root, *args):
    cmd = ["git", "-C", str(root), *args]
    p = sp.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"git {args[0]}: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout.strip()


def resolve(rev):
    return git(".", "rev-parse", "--verify", "--end-of-options", rev + "^{commit}")


def connect(home):
    home.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(home / "queue.db", timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY, base TEXT NOT NULL, tip TEXT NOT NULL,
            mode TEXT NOT NULL, label TEXT NOT NULL, submitted REAL NOT NULL,
            batch INTEGER, state TEXT NOT NULL DEFAULT 'queued');
        CREATE UNIQUE INDEX IF NOT EXISTS pending ON tickets(base,tip,mode)
            WHERE state IN ('queued','running');
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY, parent INTEGER, started REAL, finished REAL,
            mode TEXT, base TEXT, members TEXT, snapshot TEXT, tree TEXT,
            state TEXT, detail TEXT, elapsed REAL);
    """)
    return db


def frozen(db):
    row = db.execute("SELECT value FROM config WHERE key='base'").fetchone()
    if not row:
        raise RuntimeError("先 freeze <revision> 或显式指定 --base")
    return row[0]


def submit(db, args):
    if not args.revs and git(".", "status", "--porcelain"):
        raise RuntimeError("工作区有未提交改动；先提交，或显式传 HEAD 仅验证已提交内容")
    base = resolve(args.base) if args.base else frozen(db)
    tips = [(rev, resolve(rev)) for rev in args.revs or ["HEAD"]]
    # Keep queued commits alive even after a branch is rebased or removed.
    for rev in {base, *(tip for _, tip in tips)}:
        git(".", "update-ref", "refs/pa-train/inputs/" + rev, rev)
    receipts = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        for rev, tip in tips:
            key = (base, tip, args.mode)
            db.execute("INSERT OR IGNORE INTO tickets(base,tip,mode,label,submitted) VALUES (?,?,?,?,?)",
                       (*key, args.label or rev, time.time()))
            row = db.execute("SELECT * FROM tickets WHERE base=? AND tip=? AND mode=? "
                             "AND state IN ('queued','running')", key).fetchone()
            receipts.append(dict(row))
    for receipt in receipts:
        print(json.dumps(receipt, ensure_ascii=False))


def claim(db, limit, scope):
    # A new arrival must never change the membership of a running snapshot.
    with db:
        db.execute("BEGIN IMMEDIATE")
        first = db.execute("SELECT * FROM tickets WHERE state='queued' AND " + scope +
                           " ORDER BY id LIMIT 1").fetchone()
        if not first:
            return []
        rows = db.execute("SELECT * FROM tickets WHERE state='queued' AND base=? AND mode=? "
                          "ORDER BY id LIMIT ?", (first["base"], first["mode"], limit)).fetchall()
        db.executemany("UPDATE tickets SET state='running' WHERE id=?", [(t["id"],) for t in rows])
        return rows


class Conflict(Exception):
    pass


def compose(base, rows):
    head = base
    for row in rows:
        tip = row["tip"]
        ancestor = git(".", "merge-base", head, tip)
        if ancestor == tip:
            continue
        if ancestor == head:
            head = tip
            continue
        p = sp.run(["git", "merge-tree", "--write-tree", head, tip], capture_output=True, text=True)
        if p.returncode == 1:
            raise Conflict(f"ticket {row['id']}: {p.stdout}")
        if p.returncode:
            raise RuntimeError(p.stderr)
        tree = p.stdout.splitlines()[0]
        # Synthetic merge, reachable only through a private ref, not master.
        head = git(".", "-c", "user.name=Validation Train", "-c", "user.email=train@localhost",
                   "commit-tree", tree, "-p", head, "-p", tip, "-m", "validation snapshot")
    return head


def check_slot(slot, snapshot):
    if not slot.exists():
        git(".", "worktree", "add", "--quiet", "--detach", str(slot), snapshot)
    if slot.is_symlink() or Path(git(slot, "rev-parse", "--show-toplevel")).resolve() != slot:
        raise RuntimeError(f"not a dedicated worktree: {slot}")
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if git(slot, *common) != git(".", *common) or git(slot, "rev-parse", "--abbrev-ref", "HEAD") != "HEAD":
        raise RuntimeError("worker must be detached from the same repository")
    if git(slot, "status", "--porcelain"):
        raise RuntimeError(f"worker dirty; inspect {slot} (never automatically cleaned)")
    if git(slot, "rev-parse", "HEAD") != snapshot:
        git(slot, "switch", "--quiet", "--detach", snapshot)


def execute(cmd, cwd, env, log, timeout, locks):
    print("+", *cmd, file=log, flush=True)
    start = time.monotonic()
    with sp.Popen(cmd, cwd=cwd, env=env, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT,
                  pass_fds=locks, start_new_session=True) as child:
        try:
            rc = child.wait(timeout=timeout)
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            raise
    print(f"[train] {time.monotonic()-start:.2f}s rc={rc}", file=log, flush=True)
    return rc


def validate(home, rows, snapshot, log, args, locks):
    slot = home / ("fast-worker" if args.lane == "fast" else "worker")
    check_slot(slot, snapshot)
    mode, base = rows[0]["mode"], rows[0]["base"]
    # Never inherit an agent’s filter, binary override, quick flags or partial list.
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("PYADAMAS_", "SELFHOST_", "CHECKALL_", "GIT_", "CANON_", "SUITE_"))}
    tmp = home / ("fast-tmp" if args.lane == "fast" else "tmp")
    tmp.mkdir(exist_ok=True)
    env.update(BUILD_JOBS=str(args.build_jobs), SELFHOST_ASM_JOBS=str(args.jobs),
               PYADAMAS_TEST_JOBS=str(args.jobs), TMPDIR=str(tmp), PYTHONDONTWRITEBYTECODE="1")
    if mode != "full":
        env["PYADAMAS_TRAIN_REF_CACHE"] = str(home / "refs")
        env["PYADAMAS_TRAIN_SPLICE_CACHE"] = str(home / "splice")
    build = "build/lead"

    def run(cmd):
        return execute(cmd, slot, env, log, args.timeout, locks)

    if not (slot / build / "build.ninja").is_file():
        if run(["cmake", "-S", ".", "-B", build, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"]):
            return "error", "configure failed"
    # micro/smoke intentionally omit gate_build in checkall.sh.
    if mode in ("micro", "smoke") or not (slot / build / "pyadamas").is_file():
        if run(["cmake", "--build", build, "-j", str(args.build_jobs), "--target", "pyadamas"]):
            return "failed", "build failed"
    cmd = ["bash", "tools/checkall.sh", "--merge", "--base", base, "--jobs", str(args.jobs)]
    if mode != "merge":
        cmd.append("--" + mode)
    rc = run(cmd)
    log.flush()
    skipped = set()
    required = {"build", "suite", "difftest", "fixedpoint", "micro-suite"}
    with open(log.name, errors="replace") as output:
        for line in output:
            if "回退 T0（= --quick 集合）" in line:
                return "error", line.strip()
            if line.startswith("[SKIP] ") and len(line.split()) >= 2:
                name = line.split()[1]
                if name in required or name.startswith("selfhost-"):
                    return "error", line.strip()
                skipped.add(name)
    if git(slot, "rev-parse", "HEAD") != snapshot or git(slot, "status", "--porcelain"):
        return "error", "worker snapshot changed during validation"
    if rc:
        return "failed", f"gate rc={rc}"
    return "passed", "SKIP: " + ", ".join(sorted(skipped)) if skipped else ""


def batch(db, home, rows, args, locks, parent=None):
    mode, base = rows[0]["mode"], rows[0]["base"]
    ids = [r["id"] for r in rows]
    started = time.monotonic()
    with db:
        rid = db.execute("INSERT INTO runs(parent,started,mode,base,members,state) "
                         "VALUES (?,?,?,?,?,'running')",
                         (parent, time.time(), mode, base, json.dumps(ids))).lastrowid
        db.executemany("UPDATE tickets SET batch=? WHERE id=?", [(rid, i) for i in ids])
    path = home / f"run-{rid}.log"
    print(f"run={rid} {mode} tickets={ids} log={path}", flush=True)
    with path.open("w") as log:
        try:
            snapshot = compose(base, rows)
            tree = git(".", "rev-parse", snapshot + "^{tree}")
            git(".", "update-ref", f"refs/pa-train/runs/{rid}", snapshot)
            with db:
                db.execute("UPDATE runs SET snapshot=?,tree=? WHERE id=?", (snapshot, tree, rid))
            print(f"base={base} snapshot={snapshot} tree={tree}", file=log)
            state, detail = validate(home, rows, snapshot, log, args, locks)
        except Conflict as exc:
            state, detail = "conflict", str(exc)
        except (OSError, RuntimeError, sp.TimeoutExpired) as exc:
            state, detail = "error", str(exc)
        print(state, detail, file=log)
    split = (state in ("failed", "conflict") and len(rows) > 1 and args.split and mode != "full")
    elapsed = round(time.monotonic() - started, 3)
    with db:
        db.execute("UPDATE runs SET finished=?,state=?,detail=?,elapsed=? WHERE id=?",
                   (time.time(), state, detail, elapsed, rid))
        if not split:
            db.executemany("UPDATE tickets SET state=? WHERE id=?", [(state, i) for i in ids])
    print(f"run={rid} {state} {elapsed}s {detail[:180]}", flush=True)
    if split:
        mid = len(rows) // 2
        left = batch(db, home, rows[:mid], args, locks, rid)
        right = batch(db, home, rows[mid:], args, locks, rid)
        if left and right:
            print(f"run={rid}: 两半分别通过，组合仍未通过，检查交互或不稳定用例", flush=True)
    return state == "passed"


def recover(db, scope):
    with db:
        db.execute("UPDATE runs SET state='interrupted', finished=? WHERE state='running' AND " + scope,
                   (time.time(),))
        db.execute("UPDATE tickets SET state='queued',batch=NULL WHERE state='running' AND " + scope)


def worker(db, home, args):
    # Two optional lanes allow latency-sensitive probes during a long fixed-point run.
    # The simple all-in-one drain takes both locks, including during crash recovery.
    scope = {"fast": "mode IN ('micro','smoke')", "gate": "mode IN ('merge','full')", "all": "1"}[args.lane]
    with contextlib.ExitStack() as stack:
        locks = []
        for lane, name in (("gate", "worker.lock"), ("fast", "fast-worker.lock")):
            if args.lane not in (lane, "all"):
                continue
            lock = stack.enter_context((home / name).open("a"))
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError(f"{lane} 已有验证进程；submit/status 可继续使用") from None
            locks.append(lock.fileno())
        recover(db, scope)
        ok = True
        try:
            while True:
                rows = claim(db, args.batch_size, scope)
                if not rows:
                    if not args.watch:
                        break
                    time.sleep(1)
                    continue
                if not batch(db, home, rows, args, tuple(locks)):
                    ok = False
                if args.once:
                    break
        finally:
            recover(db, scope)
    return 0 if ok else 1


def status(db, home, args):
    tickets = [dict(r) for r in db.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (args.limit,))]
    runs = [dict(r) for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (args.limit,))]
    for run in runs:
        run["members"] = json.loads(run["members"])
        run["log"] = str(home / f"run-{run['id']}.log")
        if run["state"] == "running":
            run["elapsed"] = round(time.time() - run["started"], 2)
    base = dict(db.execute("SELECT key,value FROM config")).get("base")
    if args.json:
        print(json.dumps(dict(base=base, tickets=tickets, runs=runs), ensure_ascii=False))
        return
    print(f"base={base}  logs={home}/run-<id>.log")
    for t in tickets:
        print(f"ticket {t['id']:4} {t['state']:12} {t['mode']:6} {t['tip'][:12]} "
              f"run={t['batch']} {t['label']}")
    for r in runs:
        duration = "-" if r["elapsed"] is None else f"{r['elapsed']}s"
        print(f"run {r['id']:7} {r['state']:12} {r['mode']:6} tickets={r['members']} "
              f"parent={r['parent']} {duration} {(r['snapshot'] or '-')[:12]} {r['detail'] or ''}")


def verify(db, args):
    row = db.execute("SELECT * FROM runs WHERE id=?", (args.run,)).fetchone()
    if not row or row["state"] != "passed" or row["mode"] not in ("merge", "full"):
        raise RuntimeError("只有通过的 merge/full 整批可核验；微测、冲突、失败均不算")
    if args.full and row["mode"] != "full":
        raise RuntimeError("要求 T5，但记录只是日常 merge")
    base = resolve(args.base) if args.base else frozen(db)
    if base != row["base"]:
        raise RuntimeError("验证基线已变化")
    rev = resolve(args.rev)
    if git(".", "merge-base", rev, base) != base or git(".", "rev-parse", rev + "^{tree}") != row["tree"]:
        raise RuntimeError("目标提交与验证快照的树或祖先不符；请重新排队")
    print(f"verified mode={row['mode']} base={base} tree={row['tree']} rev={rev} {row['detail']}")


def positive(s):
    n = int(s)
    if n <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return n


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("freeze", help="pin default base for future submissions").add_argument("rev")
    s = sub.add_parser("submit", help="queue commits, return immediately")
    s.add_argument("revs", nargs="*")
    s.add_argument("--base")
    s.add_argument("--mode", choices=("micro", "smoke", "merge", "full"), default="merge")
    s.add_argument("--label")
    w = sub.add_parser("run", help="drain queue in a private detached worktree")
    group = w.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true")
    group.add_argument("--watch", action="store_true")
    w.add_argument("--lane", choices=("all", "fast", "gate"), default="all",
                   help="optional independent workers: fast=micro/smoke, gate=merge/full")
    w.add_argument("--batch-size", type=positive, default=4)
    w.add_argument("--split", action="store_true", help="diagnose failed batches by bisection (never full)")
    w.add_argument("--jobs", type=positive, default=8)
    w.add_argument("--build-jobs", type=positive, default=6)
    w.add_argument("--timeout", type=positive, default=1800, help="seconds per command")
    a = sub.add_parser("status", help="show receipts and run logs")
    a.add_argument("--limit", type=positive, default=20)
    a.add_argument("--json", action="store_true")
    v = sub.add_parser("verify", help="check an exact committed tree, without merging it")
    v.add_argument("run", type=positive)
    v.add_argument("rev")
    v.add_argument("--base")
    v.add_argument("--full", action="store_true")
    args = p.parse_args()
    common = Path(git(".", "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if common.name != ".git":
        raise RuntimeError("requires a non-bare repository with a primary worktree")
    home = common.parent / "build" / "selfhost-train"
    with contextlib.closing(connect(home)) as db:
        if args.action == "freeze":
            base = resolve(args.rev)
            git(".", "update-ref", "refs/pa-train/inputs/" + base, base)
            with db:
                db.execute("INSERT OR REPLACE INTO config VALUES ('base',?)", (base,))
            print(f"base={base}")
        elif args.action == "submit":
            submit(db, args)
        elif args.action == "run":
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            return worker(db, home, args)
        elif args.action == "status":
            status(db, home, args)
        else:
            verify(db, args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, sqlite3.Error) as error:
        print("train:", error, file=sys.stderr)
        sys.exit(2)
