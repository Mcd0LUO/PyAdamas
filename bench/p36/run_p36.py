#!/usr/bin/env python3
"""P36 five-language correctness smoke runner.

This script intentionally does not perform benchmark timing.  It compiles and
runs the small default N=8 workloads, normalizes CRLF to LF, compares exact
bytes against the independent Python reference, and records specialized
ordering/queue/word-frequency checks.

Formal quiet-environment measurements use tools/multilang_bench.py
--suite p36 --rounds 15 after P35 finishes and the machine is idle.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

P36_DIR = Path(__file__).resolve().parent
ROOT = P36_DIR.parents[1]
CASES = P36_DIR / "cases"
LONG = P36_DIR / "generated" / "long"
BUILD = ROOT / "build" / "p36" / "bin"
sys.path.insert(0, str(P36_DIR))

from p36_reference import (  # noqa: E402
    VALIDATOR_KIND,
    expected_output,
    structural_validate,
)

LANGS = ("pyadamas", "go", "cpp", "c", "rust")
EXTS = {
    "pyadamas": ".py",
    "go": ".go",
    "cpp": ".cpp",
    "c": ".c",
    "rust": ".rs",
}
LANG_LABEL = {
    "pyadamas": "PyAdamas",
    "go": "Go",
    "cpp": "C++",
    "c": "C",
    "rust": "Rust",
}
LANG_DIRS = {
    "pyadamas": "py",
    "go": "go",
    "cpp": "cpp",
    "c": "c",
    "rust": "rust",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_tool(name: str, env_name: str | None = None,
              default: str | None = None) -> Path | None:
    if env_name and os.environ.get(env_name):
        p = Path(os.environ[env_name])
        return p if p.is_file() else None
    found = shutil.which(name)
    if found:
        return Path(found)
    if default:
        p = ROOT / default
        if p.is_file():
            return p
    return None


def tool_info(path: Path | None,
              version_args=("--version",)) -> dict:
    info = {
        "available": path is not None,
        "path": str(path) if path else None,
        "version": None,
        "sha256": None,
        "error": None,
    }
    if path is None:
        info["error"] = "not found"
        return info
    try:
        info["sha256"] = sha256_file(path)
    except OSError as exc:
        info["error"] = str(exc)
    try:
        p = subprocess.run([str(path), *version_args], capture_output=True,
                           text=True, timeout=20)
        text = (p.stdout or p.stderr or "").strip()
        info["version"] = text.splitlines()[0] if text else None
    except (OSError, subprocess.SubprocessError) as exc:
        info["error"] = str(exc)
    return info


def clean_env() -> dict:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("PYADAMAS_"):
            del env[key]
    env["PYADAMAS_NO_PROGCACHE"] = "1"
    env["PYADAMAS_CODEGEN_JOBS"] = "1"
    env["PYADAMAS_STDLIB_DIR"] = str(ROOT / "stdlib")
    return env


def build_command(lang: str, compiler: Path, source: Path, exe: Path) -> list[str]:
    if lang == "pyadamas":
        return [str(compiler), "build", "-O2", "-o", str(exe), str(source)]
    if lang == "go":
        return ["go", "build", "-o", str(exe), str(source)]
    if lang == "cpp":
        return ["g++", "-O2", "-std=c++17", "-o", str(exe), str(source)]
    if lang == "c":
        return ["gcc", "-O2", "-o", str(exe), str(source), "-lm"]
    if lang == "rust":
        return ["rustc", "-C", "opt-level=2", "-o", str(exe), str(source)]
    raise KeyError(lang)


def run_process(cmd: list[str], env: dict, timeout: float) -> dict:
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True,
                           timeout=timeout)
        return {
            "returncode": p.returncode,
            "stdout": p.stdout,
            "stderr": p.stderr,
            "timed_out": False,
            "error": None,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "returncode": None,
            "stdout": exc.stdout or b"",
            "stderr": exc.stderr or b"",
            "timed_out": True,
            "error": "timeout after %.1fs" % timeout,
        }
    except OSError as exc:
        return {
            "returncode": None,
            "stdout": b"",
            "stderr": b"",
            "timed_out": False,
            "error": str(exc),
        }


def normalize(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def load_manifest() -> dict:
    return json.loads((P36_DIR / "p36_manifest.json").read_text(encoding="utf-8"))


def source_for(task: str, lang: str, long_mode: bool) -> Path:
    if long_mode:
        return LONG / LANG_DIRS[lang] / (task + EXTS[lang])
    return CASES / (task + EXTS[lang])


def declared_n(path: Path, fallback: int) -> int:
    if not path.is_file():
        return fallback
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"(?m)^\s*(?:#define\s+N\s+|N\s*=\s*)(\d+)", text)
    return int(m.group(1)) if m else fallback


def run_task(task: str, n: int, long_mode: bool, tools: dict,
             env: dict, timeout: float) -> dict:
    result = {
        "name": task,
        "validator": VALIDATOR_KIND[task],
        "n": n,
        "long_source": long_mode,
        "languages": {},
        "expected_sha256": None,
        "structural_checks": [],
        "structural_ok": False,
        "output_match": False,
        "ok": False,
        "error": None,
    }

    effective_n = declared_n(source_for(task, "pyadamas", long_mode), n)
    expected_text = expected_output(task, effective_n)
    expected = expected_text.encode("utf-8")
    result["n"] = effective_n
    result["expected_sha256"] = sha256_bytes(expected)
    structural = structural_validate(task, expected_text, effective_n)
    result["structural_checks"] = structural
    result["structural_ok"] = all(x["ok"] for x in structural)

    any_source = False
    for lang in LANGS:
        src = source_for(task, lang, long_mode)
        entry = {
            "available": src.is_file(),
            "source": str(src.relative_to(ROOT)) if src.is_file() else None,
            "source_sha256": sha256_file(src) if src.is_file() else None,
            "compile_ok": False,
            "compile_returncode": None,
            "compile_error": None,
            "executable": None,
            "run_returncode": None,
            "run_error": None,
            "output_sha256": None,
            "normalized_output_sha256": None,
            "crlf_detected": False,
            "output_match": False,
            "stdout_preview": None,
        }
        if not src.is_file():
            result["languages"][lang] = entry
            continue
        any_source = True

        tool = tools[lang]
        if not tool["available"]:
            entry["compile_error"] = tool.get("error") or "tool unavailable"
            result["languages"][lang] = entry
            continue

        exe = BUILD / ("%s.%s%s" % (
            task, lang, ".exe" if os.name == "nt" else ""))
        exe.parent.mkdir(parents=True, exist_ok=True)
        if exe.exists():
            exe.unlink()

        cmd = build_command(lang, Path(tool["path"]), src, exe)
        compile_result = run_process(cmd, env, max(timeout, 300.0))
        entry["compile_returncode"] = compile_result["returncode"]
        if compile_result["error"] or compile_result["returncode"] != 0:
            entry["compile_error"] = (
                compile_result["error"] or
                (compile_result["stderr"] or compile_result["stdout"])
                .decode("utf-8", "replace")[-2000:]
            )
            result["languages"][lang] = entry
            continue

        entry["compile_ok"] = True
        entry["executable"] = str(exe)
        run_result = run_process([str(exe)], env, timeout)
        entry["run_returncode"] = run_result["returncode"]
        if run_result["error"] or run_result["returncode"] != 0:
            entry["run_error"] = (
                run_result["error"] or
                (run_result["stderr"] or run_result["stdout"])
                .decode("utf-8", "replace")[-2000:]
            )
            result["languages"][lang] = entry
            continue

        raw = run_result["stdout"]
        normalized_out = normalize(raw)
        entry["output_sha256"] = sha256_bytes(raw)
        entry["normalized_output_sha256"] = sha256_bytes(normalized_out)
        entry["crlf_detected"] = b"\r\n" in raw
        entry["output_match"] = normalized_out == expected
        entry["stdout_preview"] = normalized_out.decode(
            "utf-8", "replace")[:1200]
        result["languages"][lang] = entry

    if not any_source:
        result["error"] = "no source files found"
    else:
        compiled = [x for x in result["languages"].values() if x["compile_ok"]]
        matched = [x for x in compiled if x["output_match"]]
        result["output_match"] = bool(compiled) and len(matched) == len(compiled)
        result["ok"] = (
            result["structural_ok"] and
            result["output_match"] and
            all(x["output_match"] for x in result["languages"].values()
                if x["compile_ok"])
        )
    return result


def render_markdown(report: dict) -> str:
    lines = [
        "# P36 五语言小规模正确性验证",
        "",
        "- 生成时间：%s" % report["generated_at"],
        "- 模式：**%s**；未运行性能计时或 15 轮基线。" % report["mode"],
        "- N：`%s`；输入与算法口径见 `bench/p36/p36_manifest.json`。" % report["n"],
        "- 换行：所有输出先将 CRLF 归一为 LF，再与参考实现逐字节比较。",
        "",
        "## 工具链",
        "",
        "| 语言 | 版本 | SHA-256 |",
        "|---|---|---|",
    ]
    for lang in LANGS:
        t = report["tools"][lang]
        lines.append("| %s | %s | `%s` |" % (
            LANG_LABEL[lang], t.get("version") or t.get("error") or "-",
            (t.get("sha256") or "-")[:16]))

    lines += ["", "## 用例结果", "",
              "| 用例 | 校验器 | 结果 | 语言匹配 | 结构检查 |",
              "|---|---|---|---|---|"]
    for case in report["cases"]:
        matched = sum(1 for x in case["languages"].values() if x["output_match"])
        compiled = sum(1 for x in case["languages"].values() if x["compile_ok"])
        status = "PASS" if case["ok"] else "FAIL"
        if not any(x["available"] for x in case["languages"].values()):
            status = "SKIP"
        checks = sum(1 for x in case["structural_checks"] if x["ok"])
        total_checks = len(case["structural_checks"])
        lines.append("| `%s` | `%s` | %s | %d/%d | %d/%d |" % (
            case["name"], case["validator"], status, matched, compiled,
            checks, total_checks))

    lines += ["", "## 失败详情", ""]
    failures = 0
    for case in report["cases"]:
        if case["ok"]:
            continue
        failures += 1
        lines.append("### `%s`" % case["name"])
        if case.get("error"):
            lines.append("- 用例错误：%s" % case["error"])
        for lang, entry in case["languages"].items():
            if entry["compile_error"]:
                lines.append("- %s 编译失败：`%s`" % (
                    LANG_LABEL[lang], entry["compile_error"].splitlines()[0][:240]))
            elif entry["run_error"]:
                lines.append("- %s 运行失败：`%s`" % (
                    LANG_LABEL[lang], entry["run_error"].splitlines()[0][:240]))
            elif entry["compile_ok"] and not entry["output_match"]:
                lines.append("- %s 输出不匹配（raw=%s，lf=%s，expected=%s）" % (
                    LANG_LABEL[lang], entry["output_sha256"],
                    entry["normalized_output_sha256"],
                    case["expected_sha256"]))
                preview = (entry.get("stdout_preview") or "").strip().splitlines()
                if preview:
                    lines.append("  - 实际首行：`%s`" % preview[0][:200])
        for check in case["structural_checks"]:
            if not check["ok"]:
                lines.append("- 结构检查失败 `%s`：%s" % (
                    check["name"], check.get("detail", "")))
        lines.append("")
    if failures == 0:
        lines.append("全部可用语言的规范化输出与结构检查通过。")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", type=int, default=None, help="override smoke N")
    ap.add_argument("--long", action="store_true",
                    help="use generated long sources (generate_long.py first)")
    ap.add_argument("--tasks", nargs="*", help="only these task names")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--json", default=str(BUILD / "validation.json"))
    ap.add_argument("--md", default=str(BUILD / "validation.md"))
    args = ap.parse_args(argv)

    manifest = load_manifest()
    n = args.n if args.n is not None else int(manifest["smoke_n"])
    n_display: object = n
    if args.long and args.n is None:
        n_display = manifest["long_n"]
    tasks = list(manifest["tasks"])
    if args.tasks:
        wanted = set(args.tasks)
        tasks = [x for x in tasks if x in wanted]

    tools = {
        "pyadamas": tool_info(find_tool(
            "pyadamas", "PYADAMAS_BIN",
            str(Path("build/win/pyadamas.exe")))),
        "go": tool_info(find_tool("go", "GO_BIN"), ("version",)),
        "cpp": tool_info(find_tool("g++", "CXX")),
        "c": tool_info(find_tool("gcc", "CC")),
        "rust": tool_info(find_tool("rustc", "RUSTC")),
    }

    env = clean_env()
    BUILD.mkdir(parents=True, exist_ok=True)
    cases = [run_task(name, n, args.long, tools, env, args.timeout)
             for name in tasks]

    report = {
        "schema": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": "long-source correctness smoke" if args.long
                else "small-N correctness smoke",
        "timing_ran": False,
        "n": n_display,
        "long": args.long,
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "tools": tools,
        "cases": cases,
        "all_passed": all(c["ok"] for c in cases) and bool(cases),
    }

    json_path = Path(args.json)
    md_path = Path(args.md)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(report), encoding="utf-8", newline="\n")

    passed = sum(c["ok"] for c in cases)
    print("P36 validation: %d/%d cases passed; JSON=%s MD=%s" % (
        passed, len(cases), json_path, md_path))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
