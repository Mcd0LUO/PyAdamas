#!/usr/bin/env python3
"""Static lint runner for the concatenated selfhost compiler sources.

Individual shards in ``src/`` share top-level declarations across files after
concatenation, so running ``ruff`` directly on shards produces false ``F821``
undefined-name errors. This script assembles the canonical compiler source via
``tools/selfhost_manifest.py``, replaces the single ``cimport _pa_jobs`` line
with a same-line Python stub to preserve line numbers, verifies Python syntax,
and runs ``ruff`` on the assembled file.

Exit codes:
  0: checks passed (or ``--check-emit`` succeeded without ``ruff``).
  1: syntax or blocking ``ruff`` error.
  2: ``ruff`` is not installed (unless ``--check-emit`` is given).
"""
import argparse
import ast
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
sys.path.insert(0, str(TOOLS_DIR))
import selfhost_manifest as manifest  # noqa: E402

BLOCKING_RULES = "E9,F63,F7,F82"
COMPLEXITY_RULES = "C901"
CIMPORT_STUB = "pa_jobs: object = None  # lint stub for cimport _pa_jobs as pa_jobs"
ROUND_COMMENT_PY_RE = re.compile(r"^#\s*(?:──\s*)?R\d+[a-zA-Z]?(?:[\s:：—–·（(]|$)")
ROUND_COMMENT_C_SH_RE = re.compile(
    r"^\s*(?:#|//|/\*|\*)\s*(?:──\s*)?R\d+[a-zA-Z]?(?:[\s:：—–·（(]|$)"
)
# `--stage0` is a real CLI flag still accepted by several tools; do not flag it.
LEGACY_CPP_RE = re.compile(r"cpp-final|(?<!-)\bstage0\b|\bC\+\+\s", re.I)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
PY_LEADING_TOKENS = (
    tokenize.NEWLINE,
    tokenize.NL,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENCODING,
)


def iter_python_comments_and_docstrings(text: str):
    """Yield (lineno, text, kind) for COMMENT tokens and docstring literals."""
    prev = None
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            yield tok.start[0], tok.string, "comment"
        elif tok.type == tokenize.STRING:
            if prev is None or prev.type in PY_LEADING_TOKENS:
                yield tok.start[0], tok.string, "docstring"
        if tok.type not in (tokenize.NL, tokenize.COMMENT, tokenize.ENCODING):
            prev = tok


def iter_c_comments(text: str):
    """Yield (lineno, comment_text) for C comments, skipping string literals."""
    i = 0
    n = len(text)
    line = 1
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    break
                if text[i] == "\n":
                    line += 1
                i += 1
            continue
        if text.startswith("/*", i):
            start_line = line
            end = text.find("*/", i + 2)
            if end < 0:
                end = n
            body = text[i:end + 2]
            yield start_line, body
            line += body.count("\n")
            i = end + 2
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            if end < 0:
                end = n
            yield line, text[i:end]
            i = end
            continue
        i += 1


def iter_shell_comments(text: str):
    """Yield (lineno, comment_text) for shell comments outside quotes/heredocs."""
    heredoc_end = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        if heredoc_end is not None:
            if raw.strip() == heredoc_end:
                heredoc_end = None
            continue
        stripped = raw.lstrip()
        if stripped.startswith("#!"):
            continue
        if stripped.startswith("#"):
            yield lineno, stripped
            continue
        # trailing comment: `#` at word start outside quotes
        quote = None
        i = 0
        while i < len(raw):
            c = raw[i]
            if quote:
                if c == "\\" and quote == '"':
                    i += 2
                    continue
                if c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c == "#" and (i == 0 or raw[i - 1].isspace()):
                yield lineno, raw[i:]
                break
            i += 1
        m = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", raw)
        if m:
            heredoc_end = m.group(1)


def scan_comments(root_name: str):
    """Return (legacy_count, cjk_count) over comments/docstrings under a root."""
    base = REPO_ROOT / root_name
    if not base.exists():
        return 0, 0
    legacy = 0
    cjk = 0
    for path in sorted(base.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix not in (".py", ".c", ".h", ".sh"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.suffix == ".py":
            try:
                entries = list(iter_python_comments_and_docstrings(text))
            except tokenize.TokenError:
                continue
        elif path.suffix in (".c", ".h"):
            entries = list(iter_c_comments(text))
        else:
            entries = list(iter_shell_comments(text))
        for entry in entries:
            content = entry[1]
            if LEGACY_CPP_RE.search(content):
                legacy += 1
            if CJK_RE.search(content):
                cjk += 1
    return legacy, cjk


def normalize_for_python(text: str) -> str:
    """Replace the injected ``cimport`` line while keeping line numbers intact."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.strip() == manifest.JOBS_IMPORT:
            ending = "\n" if line.endswith("\n") else ""
            out.append(CIMPORT_STUB + ending)
        else:
            out.append(line)
    return "".join(out)


def check_syntax(label: str, text: str) -> int:
    try:
        ast.parse(text, filename=label)
    except SyntaxError as exc:
        print(f"check_src_lint: syntax error in {label}:{exc.lineno}: {exc.msg}", file=sys.stderr)
        return 1
    return 0


def run_ruff(ruff: str, path: Path, select: str, extra: list[str] | None = None) -> int:
    cmd = [ruff, "check", "--no-cache", "--select", select]
    if extra:
        cmd.extend(extra)
    cmd.append(str(path))
    return subprocess.run(cmd, check=False).returncode


def check_no_round_comments() -> int:
    """Reject comments starting with round tags like ``R9`` / ``R4b`` / ``R38b``."""
    violations: list[str] = []
    for root_name in ("src", "runtime", "bootstrap", "tools"):
        base = REPO_ROOT / root_name
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix not in (".py", ".c", ".h", ".sh"):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(REPO_ROOT).as_posix()
            if path.suffix == ".py":
                try:
                    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                        if tok.type != tokenize.COMMENT:
                            continue
                        comment = tok.string
                        if ROUND_COMMENT_PY_RE.search(comment):
                            violations.append(f"{rel}:{tok.start[0]}: {comment.strip()}")
                except tokenize.TokenError:
                    continue
            else:
                for lineno, line in enumerate(text.splitlines(), 1):
                    if ROUND_COMMENT_C_SH_RE.search(line):
                        violations.append(f"{rel}:{lineno}: {line.strip()}")
    if violations:
        print("check_src_lint: disallowed round-prefixed comments found:", file=sys.stderr)
        for item in violations:
            print(f"  {item}", file=sys.stderr)
        return 1
    print("check_src_lint: no round-prefixed comments")
    return 0


def audit_comments_summary() -> None:
    """Print non-blocking counts of remaining legacy compiler references and non-English comments."""
    for root_name in ("src", "runtime", "bootstrap", "tools"):
        legacy, cjk = scan_comments(root_name)
        print(f"check_src_lint: audit {root_name}: legacy_cpp_stage0={legacy}, cjk_comments={cjk}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Lint concatenated src/ compiler sources.")
    ap.add_argument("--check-emit", action="store_true",
                    help="Only assemble and ast.parse() sources without requiring ruff.")
    ap.add_argument("--audit-comments", action="store_true",
                    help="Print report-only counts of legacy compiler references and non-English comments.")
    ap.add_argument("--complexity", action="store_true",
                    help="Run report-only C901 complexity check (exit 0 unless --strict-complexity).")
    ap.add_argument("--strict-complexity", action="store_true",
                    help="Fail when C901 exceeds --max-complexity.")
    ap.add_argument("--max-complexity", type=int, default=25,
                    help="McCabe threshold for C901 (default: 25).")
    args = ap.parse_args()

    compiler_src = normalize_for_python(manifest.compiler_text())
    frontend_src = manifest.frontend_text()

    if check_syntax("compiler_concat.py", compiler_src) != 0:
        return 1
    if check_syntax("frontend.py", frontend_src) != 0:
        return 1
    if check_no_round_comments() != 0:
        return 1
    if args.audit_comments:
        audit_comments_summary()
    print(
        f"check_src_lint: emit ok (compiler={compiler_src.count(chr(10))} lines, "
        f"frontend={frontend_src.count(chr(10))} lines)"
    )

    if args.check_emit:
        return 0

    ruff = shutil.which("ruff")
    if not ruff:
        print("check_src_lint: ruff not found on PATH", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="pa-src-lint-") as td:
        concat_path = Path(td) / "compiler_concat.py"
        # Model the selfhost language intrinsics and Python 3.14 deferred
        # annotations without suppressing undefined names in executable code.
        prologue = ("from __future__ import annotations\n"
                    "big = u64 = int\n"
                    "cast_big = cast_i64 = cast_u64 = int\n"
                    "len_bytes = len\n")
        concat_path.write_text(prologue + compiler_src, encoding="utf-8")
        rc = run_ruff(ruff, concat_path, BLOCKING_RULES)
        if rc != 0:
            print(f"check_src_lint: blocking ruff check ({BLOCKING_RULES}) failed", file=sys.stderr)
            return 1
        if args.complexity or args.strict_complexity:
            crc = run_ruff(
                ruff,
                concat_path,
                COMPLEXITY_RULES,
                ["--config", f"lint.mccabe.max-complexity={args.max_complexity}"],
            )
            if crc != 0 and args.strict_complexity:
                print(
                    f"check_src_lint: complexity check (C901 > {args.max_complexity}) failed",
                    file=sys.stderr,
                )
                return 1
            if crc != 0:
                print(
                    f"check_src_lint: report-only complexity findings above {args.max_complexity} (non-blocking)"
                )

    print("check_src_lint: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
