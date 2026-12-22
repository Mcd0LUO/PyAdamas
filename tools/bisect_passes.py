#!/usr/bin/env python3
"""Locate a failing native -O2 pass prefix using a deterministic command.

Example: python3 tools/bisect_passes.py -- build/native/pyadamas build -O2 case.py
For wrong output, supply a wrapper that compiles one entry, forwards compiler
stderr and exits nonzero on mismatch. Arguments after -- run without a shell.
Each probe uses a fresh module cache. Normal exits: 0 passes, nonzero fails;
signals, timeouts and invalid traces abort the search rather than count as bugs.

Binary search assumes failure persists through all longer prefixes. Use --linear
for transient failures (even if the full pipeline passes). A boundary identifies
a triggering prefix, not necessarily the root cause. JSON goes to stdout by
default. Tool exit: 0 found, 1 no boundary, 2 probe or usage error.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile


TRACE = re.compile(r"pass-trace index=([0-9]+) name=(\S+) us=([0-9]+)")


def parse_trace(stderr):
    passes = []
    for line in stderr.splitlines():
        if not line.startswith("pass-trace"):
            continue
        match = TRACE.fullmatch(line)
        if not match:
            raise ValueError(f"malformed pass-trace: {line[:160]}")
        index, name, us = match.groups()
        expected = len(passes) + 1
        if int(index) != expected:
            raise ValueError(f"expected pass-trace index={expected}, got {index}; compile only one entry")
        passes.append(dict(index=expected, name=name, us=int(us)))
    if not passes:
        raise ValueError("missing pass-trace; check -O2, compiler support and stderr forwarding")
    return passes


def probe(report, limit):
    record = dict(limit=limit, returncode=None, outcome="error")
    report["probes"].append(record)
    env = os.environ.copy()
    if limit is None:
        env.pop("PYADAMAS_PASS_LIMIT", None)
        env["PYADAMAS_PASS_TRACE"] = "1"
    else:
        env.pop("PYADAMAS_PASS_TRACE", None)
        env["PYADAMAS_PASS_LIMIT"] = str(limit)

    with tempfile.TemporaryDirectory(prefix="pa-bisect-") as cache:
        env.pop("PYADAMAS_MODCACHE", None)
        env.update(PYADAMAS_CACHE_DIR=cache, PYADAMAS_NO_PROGCACHE="1")
        # A predicate may itself launch the compiler. Stop its group on POSIX.
        with subprocess.Popen(report["command"], env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, start_new_session=os.name == "posix") as proc:
            try:
                _, stderr = proc.communicate(timeout=report["timeout"])
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                if os.name == "posix":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    proc.kill()
                if isinstance(exc, KeyboardInterrupt):
                    raise
                record["outcome"] = "timeout"
                raise ValueError(f"predicate timed out after {report['timeout']}s") from exc
    code = proc.returncode
    record["returncode"] = code
    if code < 0:
        record["outcome"] = "signal"
        raise ValueError(f"predicate terminated by signal {-code}")
    record["outcome"] = "fail" if code else "pass"
    if limit is None:
        report["passes"] = parse_trace(stderr.decode("utf-8", errors="replace"))
    return code != 0


def search(report):
    full_failed = probe(report, None)
    passes = report["passes"]
    low, high = 0, len(passes)
    if probe(report, low):
        return "baseline_failed"
    if report["mode"] == "linear":
        for index in range(1, high):
            if probe(report, index):
                high = index
                break
        else:
            if not full_failed:
                return "no_failure"
    else:
        if not full_failed:
            return "full_passed"
        while high - low > 1:
            mid = (low + high) // 2
            if probe(report, mid):
                high = mid
            else:
                low = mid
    if high == len(passes) and not probe(report, high):
        raise ValueError("incomplete pass-trace or inconsistent failure at final prefix")
    report["first_failure"] = passes[high - 1]
    return "found"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--linear", action="store_true", help="scan prefixes in order")
    parser.add_argument("--timeout", type=float, default=120, help="seconds per probe (default: 120)")
    parser.add_argument("--json", type=Path, metavar="FILE", help="write report here instead of stdout")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND [ARGS ...]")
    args = parser.parse_args(argv)
    if len(args.command) < 2 or args.command[0] != "--":
        parser.error("expected -- COMMAND [ARGS ...]")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")

    report = dict(command=args.command[1:], timeout=args.timeout, mode="linear" if args.linear else "binary",
                  passes=[], probes=[], first_failure=None)
    try:
        report["status"] = search(report)
    except (ValueError, OSError, OverflowError) as exc:
        report.update(status="error", error=str(exc))
        print(exc, file=sys.stderr)
    text = json.dumps(report, indent=2)
    if args.json:
        try:
            args.json.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(exc, file=sys.stderr)
            return 2
    else:
        print(text)
    return {"found": 0, "error": 2}.get(report["status"], 1)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
