#!/usr/bin/env python3
"""Cross-language same-machine benchmark: classic and realistic suites.

CPython is only a correctness oracle (3 stripped outputs must agree); it is not timed
and not included in performance tables or aggregates. Timed languages:
PyAdamas/Go/C++/C/Rust (C and Rust only when a same-named port exists under
bench/compare/ports/). Timing reuses bench/pinbench.measure_case: pinned core, 1 warmup,
interleaved rounds, wall + CPU time; conclusions use min, reports show median/p10, and
median/min > 1.10 is marked noisy and excluded from trustworthy aggregates.
Compile and link time is measured separately; PyAdamas uses `build -O2 -o` (not
--rebuild) with PYADAMAS_NO_PROGCACHE=1 to disable the program cache. Timeouts are
guarded, full details go to JSON, and the Markdown summary is in Chinese.
"""
import argparse
import datetime
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
WARMUP = 1
ORACLE_RUNS = 3
DEFAULT_ROUNDS = 15
DEFAULT_TIMEOUT = 120.0
NOISE_LIMIT = 1.10
PERF_ORDER = ("pyadamas", "go", "cpp", "c", "rust")
LABELS = {"pyadamas": "PyAdamas", "go": "Go", "cpp": "C++",
          "c": "C", "rust": "Rust"}
COMPILE_NOTES = {
    "pyadamas": "build -O2 -o (no --rebuild); PYADAMAS_NO_PROGCACHE=1 disables program cache; PYADAMAS_CODEGEN_JOBS=1; module cache not cleared",
    "go": "Go default build (GOCACHE not cleared)",
    "cpp": "g++ -O2 -std=c++17; no compiler cache",
    "c": "gcc -O2 -lm; no compiler cache",
    "rust": "rustc -C opt-level=2; no compiler cache",
}
MAX_OPT_NOTES = {
    "pyadamas": "build -O3 -o (highest supported level -O0/-O2/-O3; LTO is Linux-only); PYADAMAS_NO_PROGCACHE=1 disables program cache; PYADAMAS_CODEGEN_JOBS=1; module cache not cleared",
    "go": "Go default build (optimizations and inlining enabled by default; bounds checks kept for safety parity; GOCACHE not cleared)",
    "cpp": "g++ -O3 -march=native -std=c++17; no compiler cache",
    "c": "gcc -O3 -march=native -lm; no compiler cache",
    "rust": "rustc -C opt-level=3 -C target-cpu=native -C lto=fat -C codegen-units=1; no compiler cache",
}
REALISTIC_CAVEATS = {
    "queue_sim": (
        "LEGACY P35 口径：Python 仅队首到期出队，旧 Go 扫描任意位置；"
        "只作历史参考。P36 五语言规范见 bench/p36/cases/queue_sim.*，"
        "统一为单调截止时间、FIFO 前缀过期与尾部压缩。"
    ),
    "dict_wordfreq": (
        "LEGACY P35 口径：旧实现并列排序方向不一且只校验长度；"
        "P36 五语言规范统一为 (-count, word) 升序，并校验完整词表与哈希。"
    ),
    "str_build": (
        "LEGACY P35 口径：旧 Go 用 Builder、Python 用 join，输入和输出较弱。"
        "P36 规范使用相同 LCG 输入、60 字符转换、列表拼接语义、长度/内容哈希"
        "及末行输出；刻意改变增长/复制复杂度的变体仅作展示。"
    ),
}

P36_MANIFEST_PATH = ROOT / "bench" / "p36" / "p36_manifest.json"
P36_CASE_DIR = ROOT / "bench" / "p36" / "cases"
P36_LONG_DIR = ROOT / "bench" / "p36" / "generated" / "long"
P36_CLASSIC_LONG_DIR = ROOT / "bench" / "p36" / "generated" / "classic_long"
P36_REFERENCE_DIR = ROOT / "bench" / "p36"

sys.path.insert(0, str(ROOT / "bench"))
import pinbench


class BenchError(RuntimeError):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def clean_env():
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("PYADAMAS_"):
            del env[key]
    env["PYADAMAS_NO_PROGCACHE"] = "1"
    env["PYADAMAS_CODEGEN_JOBS"] = "1"
    env["PYADAMAS_STDLIB_DIR"] = str(ROOT / "stdlib")
    return env


def read_n(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    patterns = (
        r"^(\s*#define\s+N\s+)(\d+)",
        r"^(\s*(?:static\s+)?(?:constexpr\s+)?(?:const\s+)?(?:(?:int|i32|i64|usize)\s+)?N"
        r"(?:\s*:\s*[^=\n]+)?\s*=\s*)(\d+)",
    )
    for pattern in patterns:
        m = re.search(pattern, text, re.M)
        if m:
            return int(m.group(2))
    return None


P36_EXTS = {
    "pyadamas": ".py",
    "go": ".go",
    "cpp": ".cpp",
    "c": ".c",
    "rust": ".rs",
}


def discover_cases(root=ROOT, suite="classic", source_dir=None,
                   lang_layout=False):
    root = Path(root)
    if source_dir is not None:
        cdir = Path(source_dir)
        if not cdir.is_absolute():
            cdir = root / cdir
    elif suite == "realistic":
        cdir = root / "bench" / "realistic"
    elif suite == "p36":
        cdir = P36_CASE_DIR
    else:
        cdir = root / "bench" / "compare"

    pdir = cdir / "ports" if suite == "classic" and not lang_layout else cdir
    scan_dir = cdir / "py" if lang_layout and (cdir / "py").is_dir() else cdir
    cases = []

    def path_for(name, lang, ext):
        if lang_layout:
            lang_dir = "py" if lang == "pyadamas" else lang
            return cdir / lang_dir / (name + ext)
        if suite == "classic" and lang in ("c", "rust"):
            return pdir / (name + ext)
        return cdir / (name + ext)

    if suite == "p36":
        manifest = json.loads(P36_MANIFEST_PATH.read_text(encoding="utf-8"))
        names = list(manifest["tasks"].keys())
        for name in names:
            py = path_for(name, "pyadamas", ".py")
            if not py.is_file():
                continue
            task_meta = manifest["tasks"].get(name, {})
            entry = {
                "name": name,
                "py": py,
                "n": read_n(py),
                "validator": task_meta.get("validator"),
                "ranking_group": task_meta.get("ranking_group", "primary"),
                "rankable": bool(task_meta.get("rankable", True)),
                "include_in_aggregate": bool(
                    task_meta.get("include_in_primary_aggregate", True)),
                "workload": task_meta.get("outer_work"),
            }
            for lang, ext in P36_EXTS.items():
                if lang == "pyadamas":
                    continue
                p = path_for(name, lang, ext)
                entry[lang] = p if p.is_file() else None
            cases.append(entry)
        return cases, cdir

    if suite == "realistic":
        names = sorted(p.stem for p in scan_dir.glob("*.py") if p.stem != "run_realistic")
        for name in names:
            py = path_for(name, "pyadamas", ".py")
            if not py.is_file():
                continue
            go = path_for(name, "go", ".go")
            cases.append({"name": name, "py": py, "n": read_n(py),
                          "go": go if go.is_file() else None,
                          "cpp": None, "c": None, "rust": None})
        return cases, cdir

    names = sorted(p.stem for p in scan_dir.glob("*.py") if p.stem != "run_compare")
    for name in names:
        py = path_for(name, "pyadamas", ".py")
        if not py.is_file():
            continue
        entry = {"name": name, "py": py, "n": read_n(py),
                 "ranking_group": "classic", "rankable": True,
                 "include_in_aggregate": True}
        for lang, ext in (("go", ".go"), ("cpp", ".cpp")):
            p = path_for(name, lang, ext)
            entry[lang] = p if p.is_file() else None
        for lang, ext in (("c", ".c"), ("rust", ".rs")):
            p = path_for(name, lang, ext)
            entry[lang] = p if p.is_file() else None
        cases.append(entry)
    return cases, pdir


def resolve_path(cmd):
    if not cmd:
        return None
    p = Path(str(cmd))
    if p.is_file():
        return p.resolve()
    found = shutil.which(str(cmd))
    return Path(found).resolve() if found else None


def probe_tool(cmd, version_args, env, timeout):
    info = {"requested": str(cmd), "available": False, "path": None,
            "sha256": None, "version": None, "error": None}
    resolved = resolve_path(cmd)
    if resolved is None:
        info["error"] = "not found"
        return info
    info["path"] = str(resolved)
    info["available"] = True
    try:
        info["sha256"] = sha256_file(resolved)
    except OSError as exc:
        info["error"] = str(exc)
    if version_args is not None:
        try:
            p = subprocess.run([str(resolved)] + list(version_args), env=env,
                               capture_output=True, text=True,
                               timeout=min(timeout, 30.0))
            text = (p.stdout or p.stderr or "").strip()
            if text:
                info["version"] = text.splitlines()[0]
            elif p.returncode != 0:
                info["error"] = "version rc=%d" % p.returncode
        except (OSError, subprocess.SubprocessError) as exc:
            info["error"] = "version failed: " + str(exc)
    return info


def probe_environment(args, env, timeout):
    compiler_path = resolve_path(args.compiler)
    if compiler_path is None or not os.access(str(compiler_path), os.X_OK):
        raise BenchError("compiler not executable: " + str(args.compiler))
    tools = {
        "compiler": probe_tool(compiler_path, ["--version"], env, timeout),
        "python": probe_tool(sys.executable, ["--version"], env, timeout),
        "go": probe_tool(args.go, ["version"], env, timeout),
        "cpp_compiler": probe_tool(args.cxx, ["--version"], env, timeout),
        "c_compiler": probe_tool(args.cc, ["--version"], env, timeout),
        "rustc": probe_tool(args.rustc, ["--version"], env, timeout),
    }
    rt_name = "rt_win64_full.a" if os.name == "nt" else "rt.o"
    runtime = compiler_path.parent / rt_name
    rt = {"path": str(runtime), "available": runtime.is_file(),
          "sha256": None, "size_bytes": None, "error": None}
    if runtime.is_file():
        rt["sha256"] = sha256_file(runtime)
        rt["size_bytes"] = runtime.stat().st_size
    else:
        rt["error"] = "runtime object not found"
    tools["runtime_object"] = rt
    time_bin = "/usr/bin/time" if Path("/usr/bin/time").is_file() else shutil.which("time")
    tools["time"] = {"path": time_bin, "available": bool(time_bin)}
    return tools


def cpu_model():
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
                if name:
                    return name
        except OSError:
            pass
        return platform.processor() or "unknown"
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def pin_prefix(cpu):
    # On Windows, pinbench.measure_case pins via Win32; compilation and oracle runs stay unpinned.
    if os.name == "nt":
        return []
    return ["taskset", "-c", str(cpu)] if cpu is not None else []


def run_cmd(cmd, env, timeout, prefix):
    argv = list(prefix) + [str(x) for x in cmd]
    t0 = time.perf_counter()
    try:
        p = subprocess.run(argv, env=env, capture_output=True, timeout=timeout)
        return {"ok": True, "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                "returncode": p.returncode, "stdout": p.stdout,
                "stderr": p.stderr, "timed_out": False, "error": None}
    except subprocess.TimeoutExpired:
        return {"ok": False, "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                "returncode": None, "stdout": b"", "stderr": b"",
                "timed_out": True,
                "error": "timeout after %.3fs" % timeout}
    except OSError as exc:
        return {"ok": False, "elapsed_ms": None, "returncode": None,
                "stdout": b"", "stderr": b"", "timed_out": False,
                "error": str(exc)}


def run_oracle(py, env, timeout, prefix):
    outs = []
    for i in range(ORACLE_RUNS):
        res = run_cmd([sys.executable, str(py)], env, timeout, prefix)
        if not res["ok"] or res["returncode"] != 0:
            return {"ok": False, "runs": ORACLE_RUNS,
                    "error": res["error"] or ("rc=%s" % res["returncode"]),
                    "stdout": b""}
        outs.append(res["stdout"].strip())
    stable = all(x == outs[0] for x in outs)
    return {"ok": stable, "runs": ORACLE_RUNS, "stable": stable,
            "stdout": outs[0], "stdout_sha256": sha256_bytes(outs[0]),
            "stdout_bytes": len(outs[0]),
            "stdout_preview": outs[0].decode("utf-8", "replace")[:1000],
            "timed": False, "performance_table": False,
            "error": None if stable else "CPython oracle output changed across runs"}


def stats_ms(samples):
    if not samples:
        return {"n": 0}
    st = pinbench.stats([x / 1000.0 for x in samples])
    return {"n": st["n"], "min_ms": st["min"] * 1000.0,
            "median_ms": st["median"] * 1000.0, "p10_ms": st["p10"] * 1000.0,
            "max_ms": st["max"] * 1000.0, "mean_ms": st["mean"] * 1000.0}


def build_specs(case, tools, suite, work, max_opt=False):
    allowed = ("pyadamas", "go") if suite == "realistic" else PERF_ORDER
    notes = MAX_OPT_NOTES if max_opt else COMPILE_NOTES
    specs = {}
    name = case["name"]
    sources = {"pyadamas": case["py"], "go": case.get("go"),
               "cpp": case.get("cpp"), "c": case.get("c"),
               "rust": case.get("rust")}
    compiler = tools["compiler"]
    runtime = tools["runtime_object"]
    tool_for = {"go": tools["go"], "cpp": tools["cpp_compiler"],
                "c": tools["c_compiler"], "rust": tools["rustc"]}
    for lang in allowed:
        src = sources.get(lang)
        if src is None:
            continue
        spec = {"lang": lang, "source": str(src),
                "source_sha256": sha256_file(src),
                "available": True, "reason": None,
                "compile_command": None, "run_command": None,
                "compile_note": notes[lang],
                "executable": None, "executable_bytes": None,
                "compile_ok": True, "compile_link_ms": None,
                "compile_returncode": None, "compile_error": None,
                "samples_ms": [], "stats_ms": {"n": 0},
                "cpu_samples_ms": [], "cpu_stats_ms": {"n": 0},
                "sched_retries": 0,
                "mismatches": [], "error": None, "hard_failed": False,
                "output_matches_oracle": None,
                "noise_ratio": None, "noise": False,
                "eligible_for_ranking": False,
                "trustworthy_for_aggregate": False,
                "peak_rss_kb": None, "rss_method": None, "rss_error": None,
                "rss_output_matches": None}
        if lang == "pyadamas":
            if not compiler["available"] or not runtime["available"]:
                spec["available"] = False
                spec["reason"] = "compiler or runtime object unavailable"
                spec["compile_ok"] = False
            else:
                py_opt = "-O3" if max_opt else "-O2"
                suffix = ".exe" if os.name == "nt" else ""
                exe = work / (name + ".pyadamas" + suffix)
                spec["executable"] = str(exe)
                spec["compile_command"] = [str(compiler["path"]), "build", py_opt,
                                            "-o", str(exe), str(src)]
                spec["run_command"] = [str(exe)]
        else:
            tool = tool_for.get(lang)
            if tool is None or not tool.get("available"):
                spec["available"] = False
                spec["reason"] = LABELS[lang] + " tool unavailable"
                spec["compile_ok"] = False
            else:
                suffix = ".exe" if os.name == "nt" else ""
                exe = work / (name + "." + lang + suffix)
                spec["executable"] = str(exe)
                if lang == "go":
                    spec["compile_command"] = [str(tool["path"]), "build", "-o",
                                                str(exe), str(src)]
                elif lang == "cpp":
                    opt_args = ["-O3", "-march=native"] if max_opt else ["-O2"]
                    spec["compile_command"] = [str(tool["path"])] + opt_args + [
                        "-std=c++17", "-o", str(exe), str(src)]
                elif lang == "c":
                    opt_args = ["-O3", "-march=native"] if max_opt else ["-O2"]
                    spec["compile_command"] = [str(tool["path"])] + opt_args + [
                        "-o", str(exe), str(src), "-lm"]
                elif lang == "rust":
                    opt_args = (["-C", "opt-level=3", "-C", "target-cpu=native",
                                 "-C", "lto=fat", "-C", "codegen-units=1"]
                                if max_opt else ["-C", "opt-level=2"])
                    spec["compile_command"] = [str(tool["path"])] + opt_args + [
                        "-o", str(exe), str(src)]
                spec["run_command"] = [str(exe)]
        specs[lang] = spec
    return specs


def compile_spec(spec, env, timeout, prefix):
    if not spec["available"] or spec["compile_command"] is None:
        return
    res = run_cmd(spec["compile_command"], env, timeout, prefix)
    spec["compile_link_ms"] = res["elapsed_ms"]
    spec["compile_returncode"] = res["returncode"]
    if not res["ok"]:
        spec["compile_ok"] = False
        spec["compile_error"] = res["error"] or "compile failed"
        spec["hard_failed"] = True
        return
    if res["returncode"] != 0:
        spec["compile_ok"] = False
        spec["compile_error"] = (res["stdout"] + res["stderr"]).decode("utf-8", "replace")[-2000:]
        spec["hard_failed"] = True
        return
    exe = Path(spec["executable"])
    if not exe.is_file():
        spec["compile_ok"] = False
        spec["compile_error"] = "compile succeeded but executable missing"
        spec["hard_failed"] = True
        return
    spec["executable_bytes"] = exe.stat().st_size


def record_mismatch(spec, actual, oracle, round_label):
    actual = actual.strip()
    expected = oracle["stdout"].strip()
    spec["mismatches"].append({
        "round": round_label,
        "stdout_sha256": sha256_bytes(actual),
        "stdout_bytes": len(actual),
        "expected_stdout_sha256": sha256_bytes(expected),
        "actual_stdout": actual.decode("utf-8", "replace"),
        "expected_stdout": expected.decode("utf-8", "replace"),
    })


def p36_structural_validation(case, actual_text):
    if not case.get("validator"):
        return None
    if str(P36_REFERENCE_DIR) not in sys.path:
        sys.path.insert(0, str(P36_REFERENCE_DIR))
    try:
        from p36_reference import structural_validate
        checks = structural_validate(case["name"], actual_text,
                                     int(case.get("n") or 0))
    except Exception as exc:  # a validator bug must not be mistaken for a pass
        return {"ok": False, "checks": [], "error": str(exc)}
    return {"ok": all(item.get("ok") for item in checks), "checks": checks}


def measure_rss(cmd, env, timeout, prefix, rss_path, tools):
    time_bin = tools["time"].get("path")
    if not time_bin:
        return {"peak_rss_kb": None, "method": None,
                "error": "/usr/bin/time unavailable"}
    try:
        rss_path.unlink()
    except FileNotFoundError:
        pass
    argv = list(prefix) + [str(time_bin), "-f", "%M", "-o", str(rss_path)] + [str(x) for x in cmd]
    try:
        p = subprocess.run(argv, env=env, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"peak_rss_kb": None, "method": "/usr/bin/time -f %M",
                "error": "timeout after %.3fs" % timeout}
    except OSError as exc:
        return {"peak_rss_kb": None, "method": "/usr/bin/time -f %M", "error": str(exc)}
    rss = None
    err = None
    try:
        rss = int(rss_path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError) as exc:
        err = "cannot parse RSS: " + str(exc)
    return {"peak_rss_kb": rss, "method": "/usr/bin/time -f %M",
            "error": err, "returncode": p.returncode,
            "stdout": p.stdout, "stderr": p.stderr}


def measure_startup(env, timeout, prefix):
    result = {"included_in_run_samples": True,
              "process_floor_ms": None, "cpython_empty_ms": None,
              "samples": {}}
    floor_cmd = (os.environ.get("COMSPEC", "cmd.exe") + " /c exit 0") \
        if os.name == "nt" else ["/bin/true"]
    floor_argv = floor_cmd.split() if isinstance(floor_cmd, str) else floor_cmd
    for key, cmd in (("process_floor", floor_argv),
                     ("cpython_empty", [sys.executable, "-c", "pass"])):
        samples = []
        for _ in range(ORACLE_RUNS):
            res = run_cmd(cmd, env, timeout, prefix)
            if res["ok"] and res["returncode"] == 0:
                samples.append(res["elapsed_ms"])
        result["samples"][key] = samples
        if samples:
            result[key + "_ms"] = pinbench.stats([x / 1000.0 for x in samples])["median"] * 1000.0
    return result


def benchmark_case(case, tools, args, env, prefix, work, cpu):
    entry = {"name": case["name"], "source": str(case["py"].relative_to(ROOT)),
             "n": case.get("n"),
             "validator": case.get("validator"),
             "ranking_group": case.get("ranking_group"),
             "rankable": case.get("rankable", True),
             "include_in_aggregate": case.get("include_in_aggregate", True),
             "workload": case.get("workload"),
             "ports": {"c": bool(case.get("c")), "rust": bool(case.get("rust"))},
             "oracle": None, "structural_validation": None,
             "languages": {}, "error": None}
    specs = build_specs(case, tools, args.suite, work,
                        max_opt=bool(getattr(args, "max_opt", False)))
    for lang in PERF_ORDER:
        if lang in specs:
            compile_spec(specs[lang], env, args.timeout, prefix)
    oracle = run_oracle(case["py"], env, args.timeout, prefix)
    entry["oracle"] = {k: v for k, v in oracle.items() if k != "stdout"}
    if not oracle["ok"]:
        entry["error"] = "CPython oracle failed: " + str(oracle.get("error"))
        for lang, spec in specs.items():
            spec["eligible_for_ranking"] = False
            spec["trustworthy_for_aggregate"] = False
            entry["languages"][lang] = spec
        return entry

    oracle_text = oracle["stdout"].decode("utf-8", "replace").replace(
        "\r\n", "\n").strip()
    structural = p36_structural_validation(case, oracle_text)
    entry["structural_validation"] = structural
    if structural is not None and not structural["ok"]:
        entry["error"] = "P36 structural validator failed"
        for lang, spec in specs.items():
            spec["eligible_for_ranking"] = False
            spec["trustworthy_for_aggregate"] = False
            spec["structural_ok"] = False
            spec["structural_checks"] = structural.get("checks", [])
            entry["languages"][lang] = spec
        return entry

    active = [lang for lang in PERF_ORDER if lang in specs and
              specs[lang]["available"] and specs[lang]["compile_ok"] and
              not specs[lang]["hard_failed"]]
    if not active:
        entry["error"] = "no performance language compiled"
        for lang, spec in specs.items():
            entry["languages"][lang] = spec
        return entry
    try:
        old_timeout = pinbench.RUN_TIMEOUT
        pinbench.RUN_TIMEOUT = args.timeout
        try:
            measured = pinbench.measure_case(
                case["name"], {lang: specs[lang]["run_command"] for lang in active},
                cpu, rounds=args.rounds, warmup=WARMUP)
        finally:
            pinbench.RUN_TIMEOUT = old_timeout
    except pinbench.MeasureError as exc:
        entry["error"] = "measurement failed: " + str(exc)
        for lang in active:
            specs[lang]["error"] = str(exc)
            specs[lang]["eligible_for_ranking"] = False
            specs[lang]["trustworthy_for_aggregate"] = False
        for lang in PERF_ORDER:
            if lang in specs:
                entry["languages"][lang] = specs[lang]
        return entry
    for lang in active:
        spec = specs[lang]
        spec["samples_ms"] = [x * 1000.0 for x in measured["samples"][lang]]
        spec["stats_ms"] = stats_ms(spec["samples_ms"])
        if lang in measured.get("cpu_samples", {}):
            spec["cpu_samples_ms"] = [x * 1000.0 for x in measured["cpu_samples"][lang]]
            spec["cpu_stats_ms"] = stats_ms(spec["cpu_samples_ms"])
        spec["sched_retries"] = measured.get("sched_retries", {}).get(lang, 0)
        actual = measured["outputs"].get(lang, "").replace("\r\n", "\n").strip()
        oracle_text = oracle["stdout"].decode("utf-8", "replace").replace("\r\n", "\n").strip()
        spec["output_matches_oracle"] = actual == oracle_text
        lang_structural = p36_structural_validation(case, actual)
        if lang_structural is not None:
            spec["structural_checks"] = lang_structural.get("checks", [])
            spec["structural_ok"] = bool(lang_structural["ok"])
            if lang_structural.get("error"):
                spec["structural_error"] = lang_structural["error"]
        else:
            spec["structural_checks"] = None
            spec["structural_ok"] = None
        if not spec["output_matches_oracle"]:
            record_mismatch(spec, actual.encode("utf-8"), oracle, "timed runs (pinbench strip)")
        st = spec["stats_ms"]
        if st.get("n") and st.get("min_ms"):
            spec["noise_ratio"] = st["median_ms"] / st["min_ms"]
            spec["noise"] = spec["noise_ratio"] > NOISE_LIMIT
        spec["eligible_for_ranking"] = (
            spec["output_matches_oracle"] and
            (lang_structural is None or spec["structural_ok"]) and
            st.get("n") == args.rounds)
        spec["trustworthy_for_aggregate"] = (
            spec["eligible_for_ranking"] and not spec["noise"])
    for lang in active:
        spec = specs[lang]
        rss_path = work / (case["name"] + "." + lang + ".rss")
        rss = measure_rss(spec["run_command"], env, args.timeout, prefix, rss_path, tools)
        spec["peak_rss_kb"] = rss.get("peak_rss_kb")
        spec["rss_method"] = rss.get("method")
        spec["rss_error"] = rss.get("error")
        if "stdout" in rss:
            spec["rss_output_matches"] = (
                rss.get("returncode") == 0 and
                rss["stdout"].strip() == oracle["stdout"].strip())
    pa = specs.get("pyadamas")
    if pa and pa["stats_ms"].get("n") and pa["stats_ms"].get("min_ms"):
        for lang, spec in specs.items():
            if lang == "pyadamas" or not spec["stats_ms"].get("n"):
                continue
            mn = spec["stats_ms"].get("min_ms")
            if mn:
                spec["min_ratio_vs_pyadamas"] = pa["stats_ms"]["min_ms"] / mn
    for lang in PERF_ORDER:
        if lang in specs:
            entry["languages"][lang] = specs[lang]
    return entry


def geomean(values):
    vals = [v for v in values if v is not None and v > 0]
    if not vals:
        return None
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def aggregate(cases, languages, suite):
    if suite == "realistic":
        return {"enabled": False,
                "reason": "realistic 仅展示场景，不做跨语言等价聚合；queue_sim/dict_wordfreq/str_build 等非严格同算法只作参考。",
                "vs_pyadamas": {}, "pairwise": {}}
    if suite == "p36":
        non_rankable = [c["name"] for c in cases
                        if not c.get("include_in_aggregate", True)
                        or c.get("ranking_group") != "primary"]
        scope = "P36 primary rankable five-language canonical cases"
    else:
        non_rankable = []
        scope = "classic 12-case historical ranking"
    present = [lang for lang in languages if any(lang in c["languages"] for c in cases)]
    vs = {}
    pairwise = {}
    for lang in present:
        if lang == "pyadamas":
            continue
        matched = []
        excluded = []
        ratios = []
        # Sensitivity only: never promote noisy samples to the ranking.
        eligible_ratios = []
        for case in cases:
            if not case.get("include_in_aggregate", True):
                continue
            a = case["languages"].get("pyadamas")
            b = case["languages"].get(lang)
            if not a or not b or not a.get("eligible_for_ranking") or not b.get("eligible_for_ranking"):
                continue
            am = a["stats_ms"].get("min_ms")
            bm = b["stats_ms"].get("min_ms")
            if not am or not bm:
                continue
            eligible_ratios.append(am / bm)
            if not a.get("trustworthy_for_aggregate") or not b.get("trustworthy_for_aggregate"):
                excluded.append(case["name"])
                continue
            matched.append(case["name"])
            ratios.append(am / bm)
        vs[lang] = {"matched_cases": matched, "n": len(matched),
                    "noise_excluded_cases": excluded,
                    "noise_sensitivity": {
                        "n": len(eligible_ratios),
                        "min_geomean_including_noise": geomean(eligible_ratios)},
                    "geomean_speedup_vs_pyadamas": geomean(ratios)}
    for i, a_lang in enumerate(present):
        for b_lang in present[i + 1:]:
            matched = []
            excluded = []
            ratios = []
            for case in cases:
                if not case.get("include_in_aggregate", True):
                    continue
                a = case["languages"].get(a_lang)
                b = case["languages"].get(b_lang)
                if not a or not b or not a.get("eligible_for_ranking") or not b.get("eligible_for_ranking"):
                    continue
                if not a.get("trustworthy_for_aggregate") or not b.get("trustworthy_for_aggregate"):
                    excluded.append(case["name"])
                    continue
                am = a["stats_ms"].get("min_ms")
                bm = b["stats_ms"].get("min_ms")
                if not am or not bm:
                    continue
                matched.append(case["name"])
                ratios.append(am / bm)
            pairwise[a_lang + "_over_" + b_lang] = {
                "a": a_lang, "b": b_lang, "matched_cases": matched,
                "n": len(matched), "noise_excluded_cases": excluded,
                "geomean_a_over_b": geomean(ratios)}
    return {"enabled": True,
            "ranking_scope": scope,
            "excluded_non_rankable_cases": non_rankable,
            "criterion": "min_ms; both output-matched/eligible and median/min <= 1.10; per-pair intersection; P36 structural checks and rank grouping are mandatory",
            "vs_pyadamas": vs, "pairwise": pairwise}


def md_ms(value):
    return "-" if value is None else "%.2f" % value


def md_cell(spec):
    if spec is None:
        return "-"
    if not spec.get("available", False):
        return "-"
    if spec.get("compile_ok") is False:
        return "ERR"
    st = spec.get("stats_ms", {})
    if not st.get("n"):
        return "ERR"
    text = "%s (%s/%s)" % (md_ms(st.get("min_ms")),
                            md_ms(st.get("median_ms")),
                            md_ms(st.get("p10_ms")))
    if spec.get("mismatches"):
        text += "*"
    if spec.get("noise"):
        text += "†"
    return text


def md_preview(text, limit=2000):
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... [truncated; full output in JSON]"


def render_markdown(report):
    lines = []
    suite = report["suite"]
    if suite == "realistic":
        title = "多语言同机基准结果（realistic 历史场景套件）"
    elif suite == "p36":
        title = "多语言同机基准结果（P36 五语言规范套件）"
    else:
        title = "多语言同机基准结果（经典 12 项历史套件）"
    lines.append("# " + title)
    lines.append("")
    lines.append("- 生成时间：`%s`" % report["generated_at"])
    p = report["platform"]
    lines.append("- 平台：`%s`；CPU：`%s`；逻辑核数：`%s`" % (
        p.get("platform"), p.get("cpu_model"), p.get("cpu_count")))
    lines.append("- 绑定核：`%s`（固定核；`pinbench.measure_case` 交错轮转；预热每语言每用例 %d 次）" % (
        p.get("cpu"), report["settings"]["warmup"]))
    lines.append("- 轮数：%d；主要结论用 min，报告 median/p10；median/min > %.2f 标噪声，不进入可信配对聚合。" % (
        report["settings"]["rounds"], NOISE_LIMIT))
    lines.append("- CPython 只作正确性 oracle（%d 次 strip 输出一致；不参与计时、性能表或聚合）。" % ORACLE_RUNS)
    lines.append("- 运行计时含进程启动，逐次核对完整 strip 输出；负载均值：`%s` → `%s`；超时：%ss。" % (
        pinbench.fmt_loadavg(p.get("loadavg_start")),
        pinbench.fmt_loadavg(p.get("loadavg_end")),
        report["settings"]["timeout_sec"]))
    lines.append("- 候选编译器：`%s` SHA-256 `%s`" % (
        report["compiler"].get("path"), report["compiler"].get("sha256")))
    lines.append("- 运行库：`%s` SHA-256 `%s`" % (
        report["runtime_object"].get("path"), report["runtime_object"].get("sha256")))
    lines.append("")
    lines.append("## 编译参数与缓存")
    lines.append("")
    if report["settings"].get("max_opt"):
        lines.append("- 模式：`--max-opt`（各语言使用最高常规优化）。PyAdamas：`<compiler> build -O3 -o <exe> <src.py>`（build 支持的最高档 -O0/-O2/-O3；LTO 仅 Linux 支持）；设置 `PYADAMAS_NO_PROGCACHE=1`、`PYADAMAS_CODEGEN_JOBS=1`、`PYADAMAS_STDLIB_DIR=<repo>/stdlib`，禁用程序缓存；模块缓存未清空。")
        lines.append("- Go：`go build -o <exe> <src.go>`（Go 默认已开启常规优化与内联；为保持内存安全等价不关闭边界检查；GOCACHE 未清空）。")
        if suite == "classic":
            lines.append("- C++：`g++ -O3 -march=native -std=c++17 -o <exe> <src.cpp>`。")
            lines.append("- C：`gcc -O3 -march=native -o <exe> <src.c> -lm`。")
            lines.append("- Rust：`rustc -C opt-level=3 -C target-cpu=native -C lto=fat -C codegen-units=1 -o <exe> <src.rs>`；Rust 状态：`%s`。" % report["rust"]["status"])
    else:
        lines.append("- PyAdamas：`<compiler> build -O2 -o <exe> <src.py>`；设置 `PYADAMAS_NO_PROGCACHE=1`、`PYADAMAS_CODEGEN_JOBS=1`、`PYADAMAS_STDLIB_DIR=<repo>/stdlib`，禁用程序缓存；不使用 `--rebuild`（当前编译器拒绝）；模块缓存未清空。")
        lines.append("- Go：`go build -o <exe> <src.go>`（Go 默认；GOCACHE 未清空）。")
        if suite == "classic":
            lines.append("- C++：`g++ -O2 -std=c++17 -o <exe> <src.cpp>`。")
            lines.append("- C：`gcc -O2 -o <exe> <src.c> -lm`。")
            lines.append("- Rust：`rustc -C opt-level=2 -o <exe> <src.rs>`；Rust 状态：`%s`。" % report["rust"]["status"])
    if suite != "classic":
        lines.append("- realistic 只使用同名 PyAdamas + Go 程序（跳过 `run_realistic.py`）；不加入 C++/C/Rust。")
    lines.append("- 编译并链接耗时每用例每语言测量一次；运行耗时为 `pinbench.measure_case` 的独立墙钟样本，并记录 CPU 时间。")
    lines.append("")
    lines.append("## 可用样本与覆盖")
    lines.append("")
    lines.append("- 用例：`%s`" % ", ".join(c["name"] for c in report["cases"]))
    if suite in ("classic", "p36"):
        lines.append("- C 端口覆盖：`%s`" % (report["coverage"]["c"] or "无"))
        lines.append("- Rust 端口覆盖：`%s`" % (report["coverage"]["rust"] or "无"))
        if report["coverage"].get("ports_dir") is False:
            lines.append("- C/Rust 源码目录不存在，对应语言未覆盖（部分覆盖允许）。")
        lines.append("- Rust 工具链：`%s`" % report["rust"]["status"])
    else:
        lines.append("- realistic 历史套件保留为展示/对照；P36 修正口径见 `bench/p36/`。")
        lines.append("- 已知历史非严格同算法：")
        for name, note in REALISTIC_CAVEATS.items():
            lines.append("  - `%s`：%s" % (name, note))
    if suite == "p36":
        groups = report.get("rank_groups", {})
        lines.append("- 可排名主组：`%s`" % (", ".join(groups.get("primary", [])) or "无"))
        lines.append("- 仅展示/不聚合：`%s`" % (", ".join(groups.get("display_only", [])) or "无"))
        lines.append("- P36 校验：排序完整顺序与内容、队列 FIFO 出队序列、词频完整并列顺序与全表、其余项目规范化逐字节比较。")
        lines.append("- 旧 realistic 与经典 12 项结果保持历史边界；长版副本位于 `bench/p36/generated/`。")
    lines.append("")
    lines.append("## 启动开销")
    lines.append("")
    st = report["startup"]
    lines.append("- 性能运行样本包含进程启动；未扣除启动时间。")
    lines.append("- 空进程 floor 中位数：`%s ms`；CPython 空解释器中位数：`%s ms`（各 %d 次独立测量；仅说明启动开销）。" % (
        md_ms(st.get("process_floor_ms")), md_ms(st.get("cpython_empty_ms")), ORACLE_RUNS))
    lines.append("")
    lines.append("## 运行结果（min ms，括号 median/p10，含启动）")
    lines.append("")
    langs = report["languages"]
    lines.append("| 用例 | " + " | ".join(LABELS.get(l, l) for l in langs) + " |")
    lines.append("|---|" + "---|" * len(langs))
    for case in report["cases"]:
        cells = []
        for lang in langs:
            cells.append(md_cell(case["languages"].get(lang)))
        lines.append("| %s | %s |" % (case["name"], " | ".join(cells)))
    lines.append("")
    lines.append("`*`：输出与 CPython oracle 不一致、编译/运行失败、超时或样本不足，**不参与排名**；`†`：median/min > 1.10，噪声，不进入可信配对聚合；`-`：无实现或工具不可用；`ERR`：无可用样本。")
    lines.append("")
    if suite in ("classic", "p36"):
        lines.append("## 聚合（仅可信同口径匹配项几何平均）")
        lines.append("")
        lines.append("| 语言 | 匹配用例数 | PyAdamas/语言 几何平均（min，>1 语言更快） | 匹配用例 | 噪声排除 |")
        lines.append("|---|---:|---:|---|---|")
        for lang in langs:
            if lang == "pyadamas":
                continue
            a = report["aggregate"]["vs_pyadamas"].get(lang, {})
            if not a or a.get("n", 0) == 0:
                lines.append("| %s | 0 | - | - | %s |" % (
                    LABELS.get(lang, lang), ", ".join(a.get("noise_excluded_cases", [])) or "-"))
            else:
                lines.append("| %s | %d | %.3f | %s | %s |" % (
                    LABELS.get(lang, lang), a["n"], a["geomean_speedup_vs_pyadamas"],
                    ", ".join(a["matched_cases"]),
                    ", ".join(a.get("noise_excluded_cases", [])) or "-"))
        lines.append("")
        for lang, a in report["aggregate"]["vs_pyadamas"].items():
            diagnostic = a.get("noise_sensitivity")
            if not diagnostic or not a.get("noise_excluded_cases"):
                continue
            ratio = diagnostic["min_geomean_including_noise"]
            if ratio is None:
                continue
            ranked = a.get("geomean_speedup_vs_pyadamas")
            warning = "；排除噪声后快慢反转" if ranked and (ranked - 1) * (ratio - 1) < 0 else ""
            lines.append("- 噪声敏感性（不排名）：PyAdamas/%s，计入噪声的有效配对 %d 项，"
                         "min 耗时几何比 %.3f%s。" % (
                             LABELS.get(lang, lang), diagnostic["n"], ratio, warning))
        lines.append("")
        lines.append("任意两语言配对几何比值（`A/B`，<1 表示 A 更快；仅可信匹配项）：")
        lines.append("")
        lines.append("| A | B | 匹配用例数 | A/B 几何平均（min） | 匹配用例 |")
        lines.append("|---|---|---:|---:|---|")
        for key, item in report["aggregate"].get("pairwise", {}).items():
            if not item.get("n"):
                continue
            lines.append("| %s | %s | %d | %.3f | %s |" % (
                LABELS.get(item["a"], item["a"]), LABELS.get(item["b"], item["b"]),
                item["n"], item["geomean_a_over_b"],
                ", ".join(item["matched_cases"])))
        lines.append("")
        lines.append("每组只使用该对语言都合格且非噪声的匹配用例；匹配用例集合与分母各自记录，不混用不等分母。")
        if suite == "p36":
            lines.append("- P36 仅聚合 `primary` 且通过专用结构校验的五语言规范用例；非同构变体和旧 realistic 定义不进入本聚合。")
        lines.append("")
    else:
        lines.append("## 聚合")
        lines.append("")
        lines.append("- realistic 仅展示场景，**不做聚合**；旧 `queue_sim`、`dict_wordfreq`、`str_build` 定义存在已知差异，只作历史参考。")
        lines.append("")
    lines.append("## 编译/产物/RSS 明细")
    lines.append("")
    lines.append("| 用例 | 语言 | 状态 | 编译+链接 ms | 可执行 bytes | 峰值 RSS KB | 墙钟 min/median/p10 ms | CPU min/median ms | 样本数 | median/min |")
    lines.append("|---|---|---|---:|---:|---:|---|---:|---:|---:|")
    for case in report["cases"]:
        for lang in langs:
            e = case["languages"].get(lang)
            if not e:
                continue
            if e.get("eligible_for_ranking") and not e.get("noise"):
                status = "合格"
            elif e.get("eligible_for_ranking") and e.get("noise"):
                status = "噪声"
            elif e.get("mismatches"):
                status = "输出不一致"
            elif e.get("error"):
                status = "错误"
            elif not e.get("available"):
                status = "不可用"
            elif not e.get("compile_ok"):
                status = "编译失败"
            else:
                status = "不合格"
            ws = e.get("stats_ms", {})
            cs = e.get("cpu_stats_ms", {})
            wall = "%s/%s/%s" % (md_ms(ws.get("min_ms")),
                                  md_ms(ws.get("median_ms")),
                                  md_ms(ws.get("p10_ms")))
            cpu = "%s/%s" % (md_ms(cs.get("min_ms")), md_ms(cs.get("median_ms")))
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                case["name"], LABELS.get(lang, lang), status,
                md_ms(e.get("compile_link_ms")),
                "-" if e.get("executable_bytes") is None else str(e["executable_bytes"]),
                "-" if e.get("peak_rss_kb") is None else str(e["peak_rss_kb"]),
                wall, cpu, ws.get("n", 0),
                "-" if e.get("noise_ratio") is None else "%.3f" % e["noise_ratio"]))
    lines.append("")
    lines.append("## 输出不一致/失败记录")
    lines.append("")
    issues = []
    for case in report["cases"]:
        for lang, e in case["languages"].items():
            for m in e.get("mismatches", []):
                issues.append((case["name"], lang, m))
            if e.get("error"):
                issues.append((case["name"], lang, {"error": e["error"]}))
    if not issues:
        lines.append("无。")
    else:
        for name, lang, m in issues:
            if "error" in m:
                lines.append("- `%s` / %s：%s" % (name, LABELS.get(lang, lang), m["error"]))
            else:
                lines.append("- `%s` / %s / %s：stdout SHA `%s`（期望 `%s`）。" % (
                    name, LABELS.get(lang, lang), m.get("round"),
                    m.get("stdout_sha256"), m.get("expected_stdout_sha256")))
                lines.append("```text")
                lines.append(md_preview(m.get("actual_stdout", "")))
                lines.append("```")
    lines.append("")
    return "\n".join(lines) + "\n"


def run_benchmark(args):
    if args.rounds < 1:
        raise BenchError("--rounds must be >= 1")
    if args.timeout <= 0:
        raise BenchError("--timeout must be > 0")
    env = clean_env()
    tools = probe_environment(args, env, args.timeout)
    cases, source_dir = discover_cases(
        ROOT, args.suite, getattr(args, "source_dir", None),
        getattr(args, "lang_layout", False))
    if args.cases:
        wanted = set(args.cases)
        cases = [c for c in cases if c["name"] in wanted or any(k in c["name"] for k in wanted)]
    if not cases:
        raise BenchError("no matching cases for suite " + args.suite)
    try:
        cpu = pinbench.pick_cpu(args.pin_cpu)
    except SystemExit as exc:
        raise BenchError(str(exc))
    pinbench.warm_cpu(cpu)
    prefix = pin_prefix(cpu)
    meta = pinbench.start_meta(cpu, args.rounds, WARMUP, "multilang-" + args.suite)
    startup = measure_startup(env, args.timeout, prefix)
    case_results = []
    with tempfile.TemporaryDirectory(prefix="pyadamas-multilang-") as td:
        work = Path(td)
        for case in cases:
            case_results.append(benchmark_case(case, tools, args, env, prefix, work, cpu))
    pinbench.finish_meta(meta)
    present_langs = [lang for lang in PERF_ORDER
                     if any(lang in c["languages"] for c in case_results)]
    if args.suite in ("classic", "p36"):
        coverage = {"ports_dir": source_dir.is_dir(),
                    "c": [c["name"] for c in case_results if c["ports"]["c"]],
                    "rust": [c["name"] for c in case_results if c["ports"]["rust"]]}
    else:
        coverage = {"ports_dir": None, "c": [], "rust": []}
    rust_available = tools["rustc"]["available"]
    rust_status = ("available: " + str(tools["rustc"].get("version") or tools["rustc"].get("path"))
                   if rust_available else
                   "unavailable: " + str(tools["rustc"].get("error")))
    report = {
        "schema": SCHEMA,
        "suite": args.suite,
        "source_dir": str(source_dir),
        "lang_layout": bool(getattr(args, "lang_layout", False)),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "platform": {
            "system": platform.system(), "release": platform.release(),
            "machine": platform.machine(), "platform": platform.platform(),
            "python": platform.python_version(), "cpu_model": cpu_model(),
            "cpu_count": os.cpu_count(), "cpu": cpu,
            "cpu_range": meta.get("cpu_range"),
            "cpu_freq_khz": meta.get("cpu_freq_khz"),
            "cpu_governor": meta.get("cpu_governor"),
            "loadavg_start": meta.get("loadavg_start"),
            "loadavg_end": meta.get("loadavg_end"),
        },
        "settings": {
            "rounds": args.rounds, "warmup": WARMUP,
            "oracle_runs": ORACLE_RUNS, "oracle_timed": False,
            "pinned": True, "pin_cpu": cpu,
            "max_opt": bool(getattr(args, "max_opt", False)),
            "affinity_backend": ("win32 SetProcessAffinityMask + GetProcessTimes "
                                 "(16ms clock-tick allowance on wall/cpu)"
                                 if os.name == "nt" else "taskset + RUSAGE_CHILDREN"),
            "timeout_sec": args.timeout,
            "timing_includes_startup": True,
            "main_metric": "min", "report_stats": ["median", "p10"],
            "noise_limit_median_over_min": NOISE_LIMIT,
            "compile_link_measured": True,
            "pyadamas_program_cache": False,
            "pyadamas_build_flags": ["-O3"] if bool(getattr(args, "max_opt", False)) else ["-O2"],
            "pyadamas_codegen_jobs": 1,
            "languages": present_langs,
            "cases": [c["name"] for c in case_results],
            "measurement": "pinbench.measure_case (fixed CPU, warmup 1, shuffled/reversed rounds, wall+CPU time)",
        },
        "tools": tools,
        "compiler": tools["compiler"],
        "runtime_object": tools["runtime_object"],
        "rust": {"status": rust_status, "available": rust_available,
                 "path": tools["rustc"].get("path"),
                 "error": tools["rustc"].get("error")},
        "coverage": coverage,
        "startup": startup,
        "languages": present_langs,
        "cases": case_results,
        "aggregate": aggregate(case_results, present_langs, args.suite),
        "scenario_only": args.suite == "realistic",
        "realistic_caveats": REALISTIC_CAVEATS if args.suite == "realistic" else {},
        "p36_metadata": (
            json.loads(P36_MANIFEST_PATH.read_text(encoding="utf-8"))
            if args.suite == "p36" else None
        ),
        "rank_groups": {
            "primary": [c["name"] for c in case_results
                        if c.get("include_in_aggregate", True)
                        and c.get("ranking_group") == "primary"],
            "display_only": [c["name"] for c in case_results
                             if not c.get("include_in_aggregate", True)
                             or c.get("ranking_group") != "primary"],
        },
    }
    return report


def build_parser():
    ap = argparse.ArgumentParser(description="多语言同机基准（经典 12 例 / realistic 6 例 / P36 六例）")
    ap.add_argument("--compiler", default=os.environ.get("PYADAMAS_BIN",
                    str(ROOT / "build/native/pyadamas")))
    ap.add_argument("--json", required=True)
    ap.add_argument("--md", required=True)
    ap.add_argument("--suite", choices=("classic", "realistic", "p36"),
                    default="classic")
    ap.add_argument("--source-dir", default=None,
                    help="override case directory; generated long layouts use "
                         "language subdirectories together with --lang-layout")
    ap.add_argument("--lang-layout", action="store_true",
                    help="source directory contains py/go/cpp/c/rust subdirectories")
    ap.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS)
    ap.add_argument("--max-opt", action="store_true",
                    help="各语言最高常规优化：PyAdamas -O3；C/C++ -O3 -march=native；"
                         "Rust opt-level=3 + target-cpu=native + fat LTO + codegen-units=1；Go 默认已开启常规最高优化")
    ap.add_argument("--pin-cpu", default="auto")
    ap.add_argument("--rustc", default=os.environ.get("RUSTC", "rustc"))
    ap.add_argument("--go", default=os.environ.get("GO_BIN") or pinbench.find_go())
    ap.add_argument("--cc", default=os.environ.get("CC", "gcc"))
    ap.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    ap.add_argument("--cases", nargs="*", default=None)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = run_benchmark(args)
    except BenchError as exc:
        print("multilang_bench: error: " + str(exc), file=sys.stderr)
        return 1
    json_path = Path(args.json)
    md_path = Path(args.md)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    print("multilang_bench: OK suite=%s cases=%d languages=%s json=%s md=%s" % (
        args.suite, len(report["cases"]), ",".join(report["languages"]),
        json_path, md_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
