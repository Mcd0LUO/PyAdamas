#!/usr/bin/env python3
"""check_config_registry.py -- 校验 PYADAMAS_* 配置注册表与代码一致（P1-2 前半）。

检查项：
  1. src/ 里出现的每个 PYADAMAS_* 标识符都在 tools/config_registry.def 中登记；
     凡被 getenv()/gate()/env_limit() 读取的名字，kind 必须是 env。
  2. affects_codegen=1 的条目按 cache 列分流：
       key      名字必须出现在 src/driver/build_cache.cpp 的缓存键文本里；
       manifest 名字必须出现在 src/driver/build_manifest.h 或 build.cpp；
       gap      已知缺口：默认只告警，--strict 时按错误处理。
  3. 文档锚点指向的文件存在（可选检查）。

用法：
    python3 tools/check_config_registry.py            # 默认树必须绿（gap 只 warning）
    python3 tools/check_config_registry.py --strict   # gap 也判红（缓存缺口清零后启用）
    python3 tools/check_config_registry.py --selftest # 注入缺失项/漏键项，断言 exit 1
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_config_registry import DefError, Entry, parse_def  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEF_PATH = ROOT / "tools" / "config_registry.def"
SRC_DIR = ROOT / "src"
CACHE_FILE = ROOT / "src" / "driver" / "build_cache.cpp"
MANIFEST_FILES = [
    ROOT / "src" / "driver" / "build_manifest.h",
    ROOT / "src" / "driver" / "build.cpp",
]

TOKEN_RE = re.compile(r"PYADAMAS_[A-Za-z0-9_]+")
ENV_READ_RE = re.compile(
    r"(?:getenv|gate|env_limit)\s*\(\s*\"(PYADAMAS_[A-Za-z0-9_]+)\""
)


@dataclass
class Scan:
    tokens: dict[str, list[str]]  # name -> [file:line, ...]
    env_reads: set[str]


def scan_src(src_dir: Path) -> Scan:
    tokens: dict[str, list[str]] = {}
    env_reads: set[str] = set()
    for path in sorted(src_dir.rglob("*")):
        if path.suffix not in (".cpp", ".h", ".hpp", ".c"):
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in TOKEN_RE.finditer(line):
                tokens.setdefault(m.group(0), []).append(f"{path}:{lineno}")
            for m in ENV_READ_RE.finditer(line):
                env_reads.add(m.group(1))
    return Scan(tokens=tokens, env_reads=env_reads)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def run_checks(entries: list[Entry], scan: Scan, cache_text: str, manifest_text: str,
               doc_root: Path | None, strict: bool) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    by_name = {e.name: e for e in entries}

    # 1) src 里出现的所有标识符必须登记。
    for name in sorted(scan.tokens):
        if name not in by_name:
            where = scan.tokens[name][0]
            errors.append(f"missing-entry: {name} 出现在 {where}，但 .def 未登记")

    # 1b) 被 getenv/gate/env_limit 读取的名字，kind 必须是 env。
    for name in sorted(scan.env_reads):
        e = by_name.get(name)
        if e is None:
            continue  # 上面已报 missing-entry
        if e.kind != "env":
            errors.append(f"kind-mismatch: {name} 在 src 被 getenv 读取，但 .def kind={e.kind}")

    # 1c) kind=env 的条目必须在 src 有读取点（防止代码删了、注册表留着）。
    for e in entries:
        if e.kind == "env" and e.name not in scan.env_reads:
            errors.append(f"not-read: {e.name} 标为 kind=env，但 src 里找不到 getenv/gate/env_limit 读取点")

    # 2) codegen 影响面 vs 缓存键。
    cache_names = {m.group(0) for m in TOKEN_RE.finditer(cache_text)}
    manifest_names = {m.group(0) for m in TOKEN_RE.finditer(manifest_text)}
    known_gaps = 0
    for e in entries:
        if not e.codegen:
            continue
        if e.cache == "key":
            if e.name not in cache_names:
                errors.append(f"missing-cache-key: {e.name} affects_codegen=1 且 cache=key，"
                              "但 src/driver/build_cache.cpp 缓存键文本里找不到它")
        elif e.cache == "manifest":
            if e.name not in manifest_names:
                errors.append(f"missing-manifest-field: {e.name} cache=manifest，"
                              "但 build_manifest.h / build.cpp 里找不到它")
        elif e.cache == "gap":
            known_gaps += 1
            msg = f"known-gap: {e.name} affects_codegen=1 但缓存键未覆盖（.def 已声明 gap，待修）"
            if strict:
                errors.append(msg)
            else:
                warnings.append(msg)
        else:
            errors.append(f"bad-cache: {e.name} affects_codegen=1 但 cache={e.cache}（须为 key/manifest/gap）")

    # 3) 文档锚点存在性。
    if doc_root is not None:
        for e in entries:
            if not e.doc:
                continue
            rel = e.doc.split("#", 1)[0]
            if not (doc_root / rel).is_file():
                warnings.append(f"missing-doc: {e.name} 的文档锚点不存在：{e.doc}")

    # 4) 反向漂移：登记了但 src 里完全没出现（只告警，宏可能只在 CMake 用）。
    for e in entries:
        if e.name not in scan.tokens:
            warnings.append(f"unused-entry: {e.name} 在 src/ 里没有任何引用")

    if known_gaps and not strict:
        warnings.append(f"summary: {known_gaps} 个已登记的缓存缺口（--strict 可判红；清单见上）")
    return errors, warnings


def emit(errors: list[str], warnings: list[str], entries: list[Entry], scan: Scan,
         label: str) -> int:
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    if errors:
        print(f"check_config_registry: FAIL（{label}）：{len(errors)} 个错误、{len(warnings)} 个告警")
        return 1
    print(f"check_config_registry: OK（{label}）：{len(entries)} 条注册、"
          f"{len(scan.env_reads)} 个 getenv 名、{len(warnings)} 个告警")
    return 0


def _def_line(name: str, kind: str, category: str, default: str, codegen: str,
              cache: str) -> str:
    return f"{name} | {kind} | {category} | {default} | {codegen} | {cache} | - | 自测条目"


def selftest() -> int:
    print("── selftest：注入缺失项 / 漏键项，断言 checker 判红 ──")
    failures: list[str] = []

    def check_case(label: str, entries_text: str, src_text: str, cache_text: str,
                   expect_rc: int, strict: bool = False) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            (root / "src" / "sample.cpp").write_text(src_text, encoding="utf-8")
            def_path = root / "registry.def"
            def_path.write_text(entries_text, encoding="utf-8")
            try:
                entries = parse_def(def_path)
            except DefError as exc:
                failures.append(f"{label}: .def 解析失败：{exc}")
                return
            scan = scan_src(root / "src")
            errors, warnings = run_checks(
                entries, scan, cache_text, "",
                doc_root=None, strict=strict)
            rc = 1 if errors else 0
            if rc != expect_rc:
                failures.append(f"{label}: 期望 rc={expect_rc}，实际 rc={rc}（errors={errors}）")
            else:
                print(f"  PASS {label}（rc={rc}）")

    base_src = (
        'static const char* a = std::getenv("PYADAMAS_KIND_OK");\n'
        'static const char* b = std::getenv("PYADAMAS_KEYED");\n'
        'static const char* c = std::getenv("PYADAMAS_GAPPED");\n'
        'static const char* d = std::getenv("PYADAMAS_UNREGISTERED");\n'
    )
    base_def = "\n".join([
        _def_line("PYADAMAS_KIND_OK", "env", "diagnostic", "off", "0", "n-a"),
        _def_line("PYADAMAS_KEYED", "env", "diagnostic", "on", "1", "key"),
        _def_line("PYADAMAS_GAPPED", "env", "diagnostic", "on", "1", "gap"),
    ]) + chr(10)
    cache_with_keyed = '{"PYADAMAS_KEYED"}'

    # 正例：覆盖完整、codegen 条目都进 key，gap 只告警。
    check_case("positive-control",
               base_def + _def_line("PYADAMAS_UNREGISTERED", "env", "diagnostic", "off", "0", "n-a") + chr(10),
               base_src, cache_with_keyed, expect_rc=0)

    # 反例 1：src 有 getenv 但 .def 漏登记 → 必须判红。
    check_case("missing-entry", base_def, base_src, cache_with_keyed, expect_rc=1)

    # 反例 2：affects_codegen=1 且 cache=key，但缓存键文件里没有它 → 必须判红。
    bad_def = "\n".join([
        _def_line("PYADAMAS_KIND_OK", "env", "diagnostic", "off", "0", "n-a"),
        _def_line("PYADAMAS_KEYED", "env", "diagnostic", "on", "1", "key"),
        _def_line("PYADAMAS_UNREGISTERED", "env", "diagnostic", "off", "0", "n-a"),
    ]) + chr(10)
    check_case("missing-cache-key", bad_def,
               'static const char* a = std::getenv("PYADAMAS_KIND_OK");\n',
               '{"PYADAMAS_OTHER"}', expect_rc=1)

    # 反例 3：gap 条目在 --strict 下也必须判红。
    gap_def = "\n".join([
        _def_line("PYADAMAS_KIND_OK", "env", "diagnostic", "off", "0", "n-a"),
        _def_line("PYADAMAS_GAPPED", "env", "diagnostic", "on", "1", "gap"),
        _def_line("PYADAMAS_UNREGISTERED", "env", "diagnostic", "off", "0", "n-a"),
    ]) + chr(10)
    check_case("gap-strict", gap_def, base_src, cache_with_keyed, expect_rc=1, strict=True)

    if failures:
        for f in failures:
            print(f"  FAIL {f}")
        print(f"selftest: FAIL（{len(failures)} 个断言失败）")
        return 1
    print("selftest: OK（4 个断言全部符合预期）")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--def", dest="def_path", type=Path, default=DEF_PATH,
                    help="注册表 .def 路径")
    ap.add_argument("--src", type=Path, default=SRC_DIR, help="src 目录")
    ap.add_argument("--cache-file", type=Path, default=CACHE_FILE,
                    help="缓存键源码（默认 src/driver/build_cache.cpp）")
    ap.add_argument("--strict", action="store_true", help="把已声明的缓存缺口也判红")
    ap.add_argument("--selftest", action="store_true", help="运行注入式自测（不需要仓库文件）")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    try:
        entries = parse_def(args.def_path)
    except DefError as exc:
        print(f"check_config_registry: FAIL: .def 解析失败：{exc}", file=sys.stderr)
        return 2

    if not args.src.is_dir():
        print(f"check_config_registry: FAIL: src 目录不存在：{args.src}", file=sys.stderr)
        return 2
    if not args.cache_file.is_file():
        print(f"check_config_registry: FAIL: 缓存键文件不存在：{args.cache_file}", file=sys.stderr)
        return 2

    scan = scan_src(args.src)
    cache_text = _read(args.cache_file)
    manifest_text = "".join(_read(p) for p in MANIFEST_FILES if p.is_file())
    errors, warnings = run_checks(entries, scan, cache_text, manifest_text,
                                  doc_root=ROOT, strict=args.strict)
    return emit(errors, warnings, entries, scan, label=str(args.def_path))


if __name__ == "__main__":
    sys.exit(main())
