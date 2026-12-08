#!/usr/bin/env python3
"""gen_config_registry.py -- 解析 tools/config_registry.def，产出清单（P1-2 前半）。

只做「单一事实源 -> 派生清单」，**不接线到编译器**：默认输出 JSON 到 stdout；
--format header 生成 C++ 头（可 --output 落盘），是否接线由 lead 决定。

用法：
    python3 tools/gen_config_registry.py               # JSON 到 stdout
    python3 tools/gen_config_registry.py --check       # 只校验 .def，失败 exit 1
    python3 tools/gen_config_registry.py --format header --output /tmp/config_registry.h
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEF_PATH = ROOT / "tools" / "config_registry.def"

KINDS = {"env", "macro", "runtime-env", "test-harness", "stale"}
CATEGORIES = {"stable", "experimental", "diagnostic"}
CACHES = {"key", "manifest", "gap", "n-a"}


@dataclass(frozen=True)
class Entry:
    name: str
    kind: str
    category: str
    default: str
    codegen: bool
    cache: str
    doc: str
    purpose: str


class DefError(Exception):
    pass


def parse_def(path: Path) -> list[Entry]:
    entries: list[Entry] = []
    seen: dict[str, int] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split("|")]
        if len(cols) != 8:
            raise DefError(f"{path}:{lineno}: 需要 8 列"
                           "（name|kind|category|default|codegen|cache|doc|purpose），"
                           f"实际 {len(cols)}")
        name, kind, category, default, codegen, cache, doc, purpose = cols
        ok_name = (name.startswith("PYADAMAS_") and name.upper() == name
                   and name[9:].replace("_", "").isalnum())
        if not ok_name:
            raise DefError(f"{path}:{lineno}: 非法开关名 {name!r}（须为 PYADAMAS_[A-Z0-9_]+）")
        if name in seen:
            raise DefError(f"{path}:{lineno}: 重复登记 {name}（首次在第 {seen[name]} 行）")
        seen[name] = lineno
        if kind not in KINDS:
            raise DefError(f"{path}:{lineno}: {name} 的 kind={kind!r} 不在 {sorted(KINDS)}")
        if category not in CATEGORIES:
            raise DefError(f"{path}:{lineno}: {name} 的 category={category!r} 不在 {sorted(CATEGORIES)}")
        if codegen not in ("0", "1"):
            raise DefError(f"{path}:{lineno}: {name} 的 codegen 列必须是 0/1，实际 {codegen!r}")
        if cache not in CACHES:
            raise DefError(f"{path}:{lineno}: {name} 的 cache={cache!r} 不在 {sorted(CACHES)}")
        if cache != "n-a" and codegen != "1":
            raise DefError(f"{path}:{lineno}: {name} codegen=0 但 cache={cache}（codegen=0 必须写 n-a）")
        if not purpose:
            raise DefError(f"{path}:{lineno}: {name} 缺 purpose")
        entries.append(Entry(
            name=name,
            kind=kind,
            category=category,
            default=default,
            codegen=(codegen == "1"),
            cache=cache,
            doc="" if doc == "-" else doc,
            purpose=purpose,
        ))
    if not entries:
        raise DefError(f"{path}: 没有任何条目")
    return entries


def to_json(entries: list[Entry]) -> str:
    payload = {
        "schema": "pyadamas-config-registry",
        "version": 1,
        "entry_count": len(entries),
        "entries": [asdict(e) for e in entries],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + chr(10)


BS = chr(92)
DQ = chr(34)


def cpp_literal(s: str) -> str:
    body = s.replace(BS, BS + BS).replace(DQ, BS + DQ)
    return DQ + body + DQ


def to_cpp(entries: list[Entry]) -> str:
    lines = [
        "// 由 tools/gen_config_registry.py 从 tools/config_registry.def 生成，不要手改。",
        "// 是否接线到编译器由 lead 决定（P1-2 前半只生成、不接线）。",
        "#pragma once",
        "#include <cstddef>",
        "",
        "namespace pyadamas::config_registry {",
        "",
        "struct Entry {",
        "    const char* name;",
        "    const char* kind;",
        "    const char* category;",
        "    const char* default_value;",
        "    bool affects_codegen;",
        "    const char* cache;",
        "    const char* doc;",
        "    const char* purpose;",
        "};",
        "",
        "inline constexpr Entry kEntries[] = {",
    ]
    for e in entries:
        cols = [
            cpp_literal(e.name),
            cpp_literal(e.kind),
            cpp_literal(e.category),
            cpp_literal(e.default),
            "true" if e.codegen else "false",
            cpp_literal(e.cache),
            cpp_literal(e.doc),
            cpp_literal(e.purpose),
        ]
        lines.append("    {" + ", ".join(cols) + "},")
    lines += [
        "};",
        "inline constexpr std::size_t kEntryCount = sizeof(kEntries) / sizeof(kEntries[0]);",
        "",
        "}  // namespace pyadamas::config_registry",
        "",
    ]
    return chr(10).join(lines) + chr(10)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--def", dest="def_path", type=Path, default=DEF_PATH,
                    help="注册表 .def 路径")
    ap.add_argument("--format", choices=["json", "header"], default="json")
    ap.add_argument("--output", type=Path, default=None, help="输出文件；缺省 stdout")
    ap.add_argument("--check", action="store_true", help="只校验 .def（不产出内容）")
    args = ap.parse_args(argv)

    try:
        entries = parse_def(args.def_path)
    except DefError as e:
        print(f"gen_config_registry: FAIL: {e}", file=sys.stderr)
        return 1

    if args.check:
        print(f"gen_config_registry: OK: {len(entries)} 条（{args.def_path}）")
        return 0

    text = to_json(entries) if args.format == "json" else to_cpp(entries)
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(f"gen_config_registry: 写出 {args.output}（{len(entries)} 条）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
