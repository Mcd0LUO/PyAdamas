"""Bounded three-way AOT differential checks; CPython is only the test oracle."""
import argparse
import ast
import hashlib
from itertools import zip_longest
import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile
import time

import build


CASES = runpy.run_path(str(build.ROOT / "tests/diff/semantic_cases.py"))
LEVELS = ("O0", "O2")


def execute(cmd, cwd, env, deadline, limit=15):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("overall budget exhausted")
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=os.name == "posix") as child:
        try:
            out, err = child.communicate(timeout=min(limit, remaining))
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            if os.name == "posix":
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                child.kill()
            child.communicate()
            if isinstance(exc, KeyboardInterrupt):
                raise
            if remaining <= limit:
                raise TimeoutError("overall budget exhausted") from exc
            return None, b"", b"timeout"
    return child.returncode, out, err


def classify(reference, compiled, ran):
    rc, _, _ = compiled
    if rc is None:
        return "compile_timeout"
    if rc < 0:
        return f"compiler_signal:{-rc}"
    if rc:
        return f"compile_error:{rc}"
    code, out, _ = ran
    if code is None:
        return "run_timeout"
    if code < 0:
        return f"signal:{-code}"
    if code != reference[0]:
        return f"exit:{code}"
    return "ok" if out == reference[1] else "wrong_output"


def record(result):
    rc, out, err = result
    return dict(rc=rc, stdout=out[:4096].decode(errors="backslashreplace"),
                stderr=err[-2048:].decode(errors="backslashreplace"),
                stdout_sha256=hashlib.sha256(out).hexdigest())


def compare(source, compiler, root, env, deadline, *, asan=False):
    path = root / "case.py"
    path.write_text(source, encoding="utf-8")
    ref = execute([sys.executable, "-I", path], root, env, deadline, 3)
    row = {"python": record(ref)}
    if ref[0] != 0:
        return ("oracle_error",), row
    statuses = []
    run_env = env
    if asan:
        run_env = dict(env, ASAN_OPTIONS="detect_leaks=1:halt_on_error=1",
                       LSAN_OPTIONS="exitcode=23", PYADAMAS_GC_THRESHOLD_MB="1")
    for level in LEVELS:
        exe = root / (level + ".exe")
        exe.unlink(missing_ok=True)
        cmd = [compiler, "build", "-" + level]
        if asan:
            cmd.append("--asan")
        compiled = execute([*cmd, "-o", exe, path], root, env, deadline)
        ran = execute([exe], root, run_env, deadline, 3) if compiled[0] == 0 else None
        status = classify(ref, compiled, ran)
        row[level] = dict(status=status, build=record(compiled), run=record(ran) if ran else None)
        statuses.append(status)
    return tuple(statuses), row


def witness(signature, row):
    """Preserve the first mismatching line pair or the compiler diagnostic, not just a nonzero rc."""
    evidence = []
    for level, status in zip(LEVELS, signature):
        if status == "wrong_output":
            expected = row["python"]["stdout"].splitlines(keepends=True)
            actual = row[level]["run"]["stdout"].splitlines(keepends=True)
            pair = next(((a, b) for a, b in zip_longest(expected, actual) if a != b), None)
            evidence.append(pair or (row["python"]["stdout_sha256"], row[level]["run"]["stdout_sha256"]))
        elif status.startswith("compile_error:"):
            evidence.append(row[level]["build"]["stderr"].splitlines()[:1])
    return signature, evidence


def reductions(source):
    """Delete whole statement groups, then simplify integer expressions."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    for node in ast.walk(tree):
        # Never delete progress statements inside a while loop.
        if isinstance(node, ast.While):
            continue
        for _, body in ast.iter_fields(node):
            if not isinstance(body, list) or not body or not isinstance(body[0], ast.stmt):
                continue
            width = max(1, len(body) // 2)
            while width:
                for i in range(0, len(body), width):
                    a, b = body[i], body[min(len(body), i + width) - 1]
                    yield "".join(lines[:a.lineno - 1] + lines[b.end_lineno:])
                width //= 2
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and node.lineno == node.end_lineno:
            for child in (node.left, node.right):
                # Offsets in AST nodes count UTF-8 bytes.
                row = lines[node.lineno - 1].encode()
                new = row[:node.col_offset] + row[child.col_offset:child.end_col_offset] + row[node.end_col_offset:]
                yield "".join(lines[:node.lineno - 1] + [new.decode()] + lines[node.lineno:])


def shrink(source, signature, predicate, budget):
    seen = {source}
    attempts = 0
    while attempts < budget:
        for candidate in reductions(source):
            if not candidate.strip() or len(candidate) >= len(source) or candidate in seen:
                continue
            seen.add(candidate)
            try:
                compile(candidate, "case.py", "exec")
            except (SyntaxError, ValueError):
                continue
            attempts += 1
            if predicate(candidate) == signature:
                source = candidate
                break
            if attempts >= budget:
                break
        else:
            break
    return source, attempts


def run(args, directory, output, report, deadline):
    compiler = directory / "pyadamas"
    if args.dev:
        result = execute(["bash", "tools/checkall.sh", "--dev"], build.ROOT,
                         dict(os.environ, PYADAMAS_BUILD_DIR=str(directory)), deadline, args.seconds)
        if result[0] != 0:
            raise RuntimeError(f"dev build failed: {record(result)}")
    runtime = directory / ("rt_asan.o" if args.asan else "rt.o")
    if args.asan:
        result = execute(["cmake", "--build", directory, "--target", "pyadamas_rt_asan"],
                         build.ROOT, build.environment(directory), deadline, args.seconds)
        if result[0] != 0:
            raise RuntimeError(f"ASan runtime build failed: {record(result)}")
    report.update(compiler=build.file_sha256(compiler), runtime=build.file_sha256(runtime), asan=args.asan,
                  python=sys.version, seed=args.seed, seeds=args.seeds)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = dict(build.environment(directory), TMPDIR=tmp, PYADAMAS_MODCACHE=str(root / "modules"),
                   PYADAMAS_NO_PROGCACHE="1", PYADAMAS_CODEGEN_JOBS="1")
        if args.asan:
            env["PYADAMAS_RT_ASAN_O"] = str(runtime)
        def probe(text):
            return compare(text, compiler, root, env, deadline, asan=args.asan)
        for name, source in CASES["programs"](args.seed, args.seeds):
            if time.monotonic() >= deadline:
                raise TimeoutError("overall budget exhausted")
            if args.only and name != args.only:
                continue
            report["active"] = name
            signature, row = probe(source)
            row.update(name=name, signature=signature, source_sha256=hashlib.sha256(source.encode()).hexdigest())
            report["cases"].append(row)
            if signature == ("ok", "ok"):
                continue
            print(name, signature, file=sys.stderr)
            report["failures"].append(name)
            folder = output / name
            folder.mkdir()
            (folder / "original.py").write_text(source, encoding="utf-8")
            if args.shrink and len(signature) == 2 and not any("timeout" in s for s in signature):
                target = witness(signature, row)
                best, attempts = shrink(source, target, lambda text: witness(*probe(text)), args.shrink)
                final, details = probe(best)
                if witness(final, details) != target:
                    raise RuntimeError(f"unstable failure: {name}")
                (folder / "reduced.py").write_text(best, encoding="utf-8")
                row["reduction"] = dict(attempts=attempts, original=len(source), reduced=len(best), details=details)
    report.pop("active", None)
    if not report["cases"]:
        raise ValueError("no matching case; check --only and seed range")
    if (report["compiler"] != build.file_sha256(compiler) or
            report["runtime"] != build.file_sha256(runtime)):
        raise RuntimeError("compiler or runtime changed during comparison")
    return int(bool(report["failures"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=os.getenv("PYADAMAS_BUILD_DIR", "build/native"))
    parser.add_argument("--dev", action="store_true", help="build first; included in overall budget")
    parser.add_argument("--asan", action="store_true", help="build ASan runtime and check leaks at low GC threshold")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--seeds", type=int, default=2, help="number of seeds per family; zero for matrix only")
    parser.add_argument("--only", help="one case identifier within the selected range")
    parser.add_argument("--shrink", type=int, default=0, help="maximum reduction probes per failure")
    parser.add_argument("--seconds", type=int, default=235)
    parser.add_argument("--out", type=Path, help="new directory for report and reproducers")
    args = parser.parse_args()
    if min(args.seed, args.seeds, args.shrink) < 0 or args.seconds < 1 or (args.dev and args.seconds > 235):
        parser.error("invalid seed, probe count or time budget (dev: 1–235 seconds)")
    start = time.monotonic()
    directory = args.build_dir.resolve()
    if args.out:
        output = args.out.resolve()
        output.mkdir(parents=True, exist_ok=False)
    else:
        directory.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix="semantics-", dir=directory))
    report = dict(cases=[], failures=[], budget=args.seconds)
    try:
        rc = run(args, directory, output, report, start + args.seconds)
        if time.monotonic() > start + args.seconds:
            raise TimeoutError("overall budget exhausted")
    except (OSError, RuntimeError, ValueError) as exc:
        report["error"] = str(exc)
        print(exc, file=sys.stderr)
        rc = 2
    report.update(seconds=round(time.monotonic()-start, 3), exit_code=rc)
    path = output / "report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"semantic diff: {len(report['cases'])} programs, {len(report['failures'])} failures, "
          f"{report['seconds']}s; {path}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
