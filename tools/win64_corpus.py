"""Cross-build the checked-in corpus and compare real Win64 PE output under Wine."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import selfhost_standalone as corpus
from selfhost_standalone import matrix


def check(src, opt, opts):
    expected = "14200\n" if src == corpus.QUEENS else matrix.expected_stdout(str(src))
    if expected is None:
        raise ValueError(f"missing expectation: {src}")
    extra, flags = matrix.case_env(str(src))
    tags = [line.partition(":")[2].strip() for line in src.read_text(encoding="utf8").splitlines()
            if line.startswith("# pyadamas:")]
    row = dict(file=src.name, opt=opt, flags=flags, tags=tags)
    with tempfile.TemporaryDirectory(dir=opts.work) as tmp:
        work = Path(tmp)
        exe = work / "case.exe"
        for name in ("tests", "README.md"):
            (work / name).symlink_to(corpus.ROOT / name)
        env = dict(matrix.base_env(), TMPDIR=tmp, TZ="CST-8", WINEDEBUG="-all", **extra)
        cache = opts.work / "modules" / str(opt) / hashlib.sha256(str(flags).encode()).hexdigest()
        build_env = dict(env, PYADAMAS_WIN64_RT=str(opts.runtime), PYADAMAS_MODCACHE=str(cache),
                         PYADAMAS_STDLIB_DIR=str(corpus.ROOT / "stdlib"), PYADAMAS_NO_FALLBACK="1")
        if opts.cc:
            build_env["PYADAMAS_CROSS_CC"] = str(opts.cc.resolve(strict=True))
        cmd = [opts.compiler, "build", "--target=win64", f"-O{opt}", "-o", exe, src]
        rc, _, err, ms, timed = matrix.run_cmd(cmd, 120, corpus.ROOT, build_env)
        row.update(build_ms=ms, rc=rc)
        if rc or timed or not exe.is_file():
            return dict(row, state="build_timeout" if timed else "build_error", detail=err[:900])
        with exe.open("rb") as binary:
            if binary.read(2) != b"MZ":
                return dict(row, state="build_error", detail="not a PE executable")
        # Wine interprets paths using its host locale. Give the guest a drive-qualified
        # private temp directory, not the host compiler’s POSIX TMPDIR.
        guest = opts.guest_root + "\\" + work.name
        env.update(LC_ALL="C.UTF-8", TMPDIR=guest, TEMP=guest, TMP=guest)
        with corpus.execution_guard(src), tempfile.TemporaryFile() as output:
            try:
                proc = subprocess.run(["wine", exe], cwd=work, env=env, timeout=opts.timeout,
                                      stdout=output, stderr=subprocess.STDOUT)
            except subprocess.TimeoutExpired:
                return dict(row, state="timeout", rc=124)
            output.seek(0)
            out = output.read(16 * 1024 * 1024 + 1)
        row.update(rc=proc.returncode)
        if proc.returncode:
            return dict(row, state="runtime_error", detail=out[-900:].decode("utf8", "replace"))
        actual = out.replace(b"\r\n", b"\n")
        want = expected.encode().replace(b"\r\n", b"\n")
        if actual != want:
            return dict(row, state="mismatch", detail=corpus.first_diff(want, actual))
        return dict(row, state="ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cc", type=Path, help="MinGW cross compiler or toolchain wrapper")
    ap.add_argument("--compiler", type=Path, required=True)
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--json", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=35)
    ap.add_argument("--case", action="append", default=[])
    args = ap.parse_args()
    args.work = args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    if args.jobs < 1 or args.timeout < 1:
        ap.error("--jobs and --timeout must be positive")
    args.guest_root = subprocess.check_output(["winepath", "-w", args.work], text=True).strip()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.compiler = args.compiler.resolve(strict=True)
    args.runtime = args.runtime.resolve(strict=True)
    paths = corpus.select_cases(names=args.case) if args.case else corpus.select_cases(full=True)
    rows = []
    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(check, src, opt, args)
                   for opt in (0, 2) for src in sorted(paths, key=corpus.cost, reverse=True)]
        for future in as_completed(futures):
            row = future.result()
            rows.append(row)
            if row["state"] != "ok":
                print(json.dumps(row, ensure_ascii=False), flush=True)
    rows.sort(key=lambda row: (row["opt"], row["file"]))
    totals = {opt: Counter(row["state"] for row in rows if row["opt"] == opt) for opt in (0, 2)}
    print(totals)
    report = dict(host="wine", target="x86_64-win64", cases=rows, totals=totals,
                  compiler_sha256=hashlib.sha256(args.compiler.read_bytes()).hexdigest(),
                  runtime_sha256=hashlib.sha256(args.runtime.read_bytes()).hexdigest())
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return int(any(row["state"] != "ok" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
