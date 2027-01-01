#!/usr/bin/env python3
"""Read-only static checks and integer wrap models for partition 11.

This script does not import PyAdamas, build anything, or execute generated
machine code.  It only records textual evidence from the current working tree.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
BE = ROOT / "src" / "backend"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


def py_function(text: str, name: str) -> str:
    start = text.index(f"def {name}")
    nxt = text.find("\ndef ", start + 1)
    return text[start:nxt if nxt != -1 else len(text)]


def c_function(text: str, signature: str) -> str:
    start = text.find(signature)
    end = text.find("\n}", start)
    return text[start:end if end != -1 else len(text)]


def global_line(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def find_line(text: str, needle: str) -> int | None:
    pos = text.find(needle)
    return global_line(text, pos) if pos >= 0 else None


def function_line(text: str, body: str, needle: str) -> int | None:
    body_start = text.find(body)
    relative = body.find(needle)
    if body_start < 0 or relative < 0:
        return None
    return global_line(text, body_start + relative)


def report(name: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'CHECK'}] {name}: {detail}")


idx = read("src/backend/o2_idx.py")
idx_win = read("src/backend/o2_idx_tail.py")
sysv = py_function(idx, "gen_index_set_o2")
win = py_function(idx_win, "gen_index_set_o2_win64")

for label, source, body in (
    ("SysV list[index]=heap gate", idx, sysv),
    ("Win64 list[index]=heap gate", idx_win, win),
):
    gate_pos = body.find("pa_gc_incr_mark_fast")
    store_match = re.search(r'%\w+",\s*o2i_mem_idx\(', body)
    slow_pos = body.find('emit(st, slow + ":")')
    guard = (
        gate_pos != -1
        and store_match is not None
        and slow_pos != -1
        and gate_pos < store_match.start()
        and gate_pos < slow_pos
    )
    report(
        label,
        guard,
        "gate="
        + str(function_line(source, body, "pa_gc_incr_mark_fast"))
        + ", first_direct_store="
        + str(function_line(source, body, store_match.group(0)) if store_match else None)
        + ", slow_label="
        + str(function_line(source, body, 'emit(st, slow + ":")')),
    )

list_core = read("runtime/selfhost/list_core_mod.py")
barrier_fn = py_function(list_core, "_gc_insert_barrier")
set_fn = py_function(list_core, "pa_list_set")
report(
    "list runtime insertion barrier",
    "pa_gc_write_barrier" in barrier_fn and "_gc_insert_barrier" in set_fn,
    f"barrier_call={find_line(list_core, 'rt.pa_gc_write_barrier(v)')}, "
    f"set_entry={find_line(list_core, 'def pa_list_set')}",
)

gc_c = read("runtime/rt_gc.c")
write_fn = c_function(gc_c, "static void gc_write_barrier" if "static void gc_write_barrier" in gc_c else "void gc_write_barrier")
report(
    "C barrier is active only in incremental marking",
    "gc_incr_state != 1" in write_fn and "gc_wb_buf" in write_fn,
    f"definition={find_line(gc_c, 'gc_write_barrier(int64_t v)')}",
)

fpslot = read("src/backend/o2_fpslot.py")
fp_regs = re.search(r"FP_SLOT_REGS\s*:\s*list\[str\]\s*=\s*\[([^\]]*)\]", fpslot, re.S)
report(
    "float slot pool remains SysV xmm8-xmm15",
    bool(fp_regs and "xmm8" in fp_regs.group(1) and "xmm15" in fp_regs.group(1)),
    re.sub(r"\s+", " ", fp_regs.group(0)) if fp_regs else "not found",
)

func_body = read("src/backend/function_body.py")
prologue = py_function(func_body, "emit_func(")
save_mov = re.search(r"\b(?:movaps|movdqa|movdqu|movupd)\b", prologue, re.I)
report(
    "SysV function prologue has no xmm save/restore",
    save_mov is None and "xorpd" in prologue,
    "xorpd="
    + str(function_line(func_body, prologue, "xorpd"))
    + ", vector_save="
    + (save_mov.group(0) if save_mov else "none"),
)

emit = read("src/backend/emit.py")
epilogue = py_function(emit, "emit_epilogue")
report(
    "SysV function epilogue has no xmm restore",
    not re.search(r"\b(?:movaps|movdqa|movdqu|movupd)\b", epilogue, re.I),
    f"epilogue_start={find_line(emit, 'def emit_epilogue')}",
)

analysis = read("src/backend/analysis.py")
analyze = py_function(analysis, "analyze_slot_regs")
report(
    "modern frame handler depth uses CFG worklist",
    "seen_depth" in analyze and "jump" in analyze and "branch" in analyze,
    f"seen_depth={find_line(analysis, 'seen_depth')}, "
    f"branch_successor={find_line(analysis, 't1 = f.blocks[ins.uses[1]]')}",
)

compat = read("docs/reference/compatibility.md")
report(
    "ordinary i64 arithmetic overflow is documented wrap behavior",
    "overflow wraps" in compat,
    f"line={find_line(compat, 'overflow wraps')}",
)

print("\n64-bit wrap model (Python integers are arbitrary precision):")
mask = (1 << 64) - 1
for a, b in ((2**63 - 1, 1), (-2**63, -1)):
    print(f"  ({a} + {b}) mod 2^64 = {(a + b) & mask}")

print("Negative index normalization at INT64_MIN with list length 10:")
idx_min = -(1 << 63)
length = 10
normalized = (idx_min + length) & mask
print(f"  normalized_unsigned={normalized}; out_of_range={normalized >= length}")
assert normalized >= length

print("\nStatic evidence complete. This script does not prove generated-code runtime behavior.")
