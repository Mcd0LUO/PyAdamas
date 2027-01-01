#!/usr/bin/env python3
"""Round-2 verification for partition 20 (tools/tests/docs consistency).
Read-only: no imports of compiled artifacts; only filesystem + import of
tools/selfhost_standalone.py (pure Python). Prints plain-text evidence.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]  # repo root
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True

def line_of(path: Path, needle: str) -> int | None:
    try:
        for i, ln in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if needle in ln:
                return i
    except OSError:
        return None
    return None

print("== 1. corpus counts ==")
run = ROOT / "tests" / "run"
pyfiles = sorted(run.glob("*.py"))
print(f"tests/run top-level *.py: {len(pyfiles)}")
tracked = {p for p in __import__("subprocess").run(
    ["git", "ls-files", "tests/run"], capture_output=True, text=True, check=True
).stdout.splitlines()}
print(f"git-tracked files under tests/run: {len(tracked)} "
      f"(py tracked: {sum(p.endswith('.py') for p in tracked)})")
new_untracked = [p.name for p in pyfiles if f"tests/run/{p.name}" not in tracked]
print("untracked *.py in tests/run:", new_untracked)

import selfhost_standalone as sh  # noqa: E402
print(f"REQUIRED={len(sh.REQUIRED)} EXTRA={len(sh.EXTRA)}")
for label, kw in [("default(core)", {}), ("full", {"full": True}),
                  ("micro", {"subset": "micro"}), ("smoke", {"subset": "smoke"})]:
    try:
        cases = sh.select_cases(**kw)
        print(f"select_cases({label}) = {len(cases)}")
    except Exception as e:  # noqa: BLE001
        print(f"select_cases({label}) ERROR {type(e).__name__}: {e}")

missing_req = [n for n in sh.REQUIRED if not (run / n).exists()]
missing_extra = [str(p) for p in sh.EXTRA if not Path(p).exists()]
print(f"missing REQUIRED files: {len(missing_req)} {missing_req[:5]}")
print(f"missing EXTRA paths: {len(missing_extra)} {missing_extra[:5]}")

print("\n== 2. CTest registration (CMakeLists.txt) ==")
cmake = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
names = re.findall(r"add_test\(\s*NAME\s+([A-Za-z0-9_]+)", cmake)
print(f"add_test NAME count={len(names)}: {names}")
print("dyn_meta in CMake:", "dyn_meta" in cmake)
rt_foreach = re.search(r"foreach\(_rt_test IN ITEMS ([^)]*)\)", cmake)
print("runtime foreach items:", rt_foreach.group(1).split() if rt_foreach else None)
# platform gating of runtime block: crude scan of if(NOT WIN32) ... endif with line numbers
for m in re.finditer(r"^(\s*)(if\s*\(\s*NOT\s+WIN32\s*\))", cmake, re.M):
    print(f"NOT WIN32 block starts at line {cmake[:m.start()].count(chr(10))+1}")

print("\n== 3. stale runtime C/H path references in docs (excl docs/audit) ==")
pat = re.compile(r"(?<![A-Za-z0-9_./-])(?:tests/)?runtime/[A-Za-z0-9_./-]+\.(?:c|h|inc)")
audit = ROOT / "docs" / "audit"
by_file: dict[str, list[tuple[int, str, bool]]] = {}
for md in sorted((ROOT / "docs").rglob("*.md")):
    if audit in md.parents or md == audit:
        continue
    rel = md.relative_to(ROOT).as_posix()
    text = md.read_text(encoding="utf-8", errors="replace")
    historical = any(k in "\n".join(text.splitlines()[:12]) for k in
                     ("historical", "pre-migration", "retired", "迁移", "历史"))
    hits = []
    for i, ln in enumerate(text.splitlines(), 1):
        for m in pat.finditer(ln):
            frag = m.group(0).rstrip(").,;:`*\"'")
            # strip an optional tests/ prefix for existence check
            candidates = [ROOT / frag, ROOT / "tests" / Path(frag).name]
            exists = any(c.exists() for c in candidates)
            hits.append((i, frag, exists))
    if hits:
        by_file[rel] = [(i, f, ex) for i, f, ex in hits]

missing_total = 0
for rel, hits in by_file.items():
    miss = [h for h in hits if not h[2]]
    missing_total += len(miss)
    flag = "HIST?" if any(k in "\n".join((ROOT/rel).read_text(encoding='utf-8', errors='replace').splitlines()[:12])
                          for k in ("historical","pre-migration","retired","迁移","历史")) else "current"
    print(f"\n{rel} [{flag}] refs={len(hits)} missing={len(miss)}")
    for i, f, ex in miss[:12]:
        print(f"  :{i} {'OK ' if ex else 'MISS'} {f}")
print(f"\nfiles with refs={len(by_file)}, distinct missing occurrences={missing_total}")

print("\n== 4. specific round-1 items ==")
gc = ROOT / "tests" / "gc_conservative.sh"
for i, ln in enumerate(gc.read_text(encoding="utf-8").splitlines(), 1):
    if "build" in ln and "-O" in ln:
        print(f"gc_conservative.sh:{i}: {ln.strip()}")
cli = ROOT / "src" / "driver" / "cli.py"
for i, ln in enumerate(cli.read_text(encoding="utf-8").splitlines(), 1):
    if 'a not in ("-O0"' in ln or '"-O1"' in ln:
        print(f"cli.py:{i}: {ln.strip()}")
p2 = ROOT / "docs" / "design" / "p2-review.md"
if p2.exists():
    for i, ln in enumerate(p2.read_text(encoding="utf-8").splitlines(), 1):
        if "runtime_selfhost_random" in ln or "random.pysig" in ln or "random.py" in ln:
            print(f"p2-review.md:{i}: {ln.strip()[:160]}")
    link = re.findall(r"\[[^\]]*\]\(([^)]*random[^)]*)\)", p2.read_text(encoding="utf-8"))
    print("random links:", link)
tm = ROOT / "tools" / "README.md"
for i, ln in enumerate(tm.read_text(encoding="utf-8").splitlines(), 1):
    if "check-manifest" in ln or "322" in ln or "245" in ln or "1022" in ln or "944" in ln:
        print(f"tools/README.md:{i}: {ln.strip()[:160]}")
ts = ROOT / "tools" / "table_suite.py"
print("check_manifest argparse line:", line_of(ts, "--check-manifest"))
ki = ROOT / "docs" / "reference" / "known-issues.md"
for i, ln in enumerate(ki.read_text(encoding="utf-8").splitlines(), 1):
    if "dyn_meta" in ln or "historical" in ln.lower() or "pre-migration" in ln.lower():
        print(f"known-issues.md:{i}: {ln.strip()[:160]}")
print("DONE")
