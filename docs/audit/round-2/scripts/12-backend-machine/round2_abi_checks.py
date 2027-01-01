#!/usr/bin/env python3
"""Static arithmetic checks for round-2 partition 12.

These models mirror the current compiler formulas in:
- src/backend/data.py::emit_callback_trampolines (SysV)
- src/backend/win64.py::abi_emit_callback_win64 and abi_ext_place_win64
- src/backend/function_body.py::emit_win64_stack_probe
- src/shared/runtime_abi.py::RT_PROTOTYPES

They do not compile or execute PyAdamas-generated code.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
SYSV_GP = 6
SYSV_FP = 8
WIN_GP = 4
WIN_SHADOW = 32
PAGE = 4096


def sysv_callback(types: str):
    """Return (source description, unified positional destination) per arg."""
    gp = fp = spilled = 0
    out = []
    for p, kind in enumerate(types):
        if kind == "f":
            if fp < SYSV_FP:
                src = f"xmm{fp}"
                fp += 1
            else:
                src = f"in-stack[{spilled}]"
                spilled += 1
        else:
            if gp < SYSV_GP:
                src = f"gp{gp}"
                gp += 1
            else:
                src = f"in-stack[{spilled}]"
                spilled += 1
        dst = f"gp{p}" if p < SYSV_GP else f"out-stack[{p - SYSV_GP}]"
        out.append((p, kind, src, dst))
    return out


def win_callback(types: str):
    out = []
    for p, kind in enumerate(types):
        if p < WIN_GP:
            src = f"xmm{p}" if kind == "f" else f"gp{p}"
        else:
            src = f"in-stack[{p - WIN_GP}]"
        dst = f"gp{p}" if p < WIN_GP else f"out-stack[{p - WIN_GP}]"
        out.append((p, kind, src, dst))
    return out


def win_struct_place(arg_sizes, ret_size=0):
    """Model only stack/copy geometry for non-byval Win64 struct arguments."""
    hidden_ret = ret_size > 8
    pos = 1 if hidden_ret else 0
    stack_args = 0
    copies = []
    for size in arg_sizes:
        byval = size in (1, 2, 4, 8)
        if not byval:
            if pos >= WIN_GP:
                stack_args += 1
            copies.append(size)
        pos += 1
    head_qwords = WIN_SHADOW // 8 + stack_args
    ret_tail = 8 if hidden_ret else (32 if ret_size else 0)
    cursor = head_qwords * 8 + ret_tail
    ranges = []
    for size in copies:
        ranges.append((cursor, cursor + ((size + 7) // 8) * 8))
        cursor += ((size + 7) // 8) * 8
    extra = cursor - head_qwords * 8
    return {
        "shadow_and_arg_bytes": WIN_SHADOW + 8 * stack_args,
        "hidden_save": head_qwords * 8 if hidden_ret else None,
        "copy_ranges": ranges,
        "extra_after_args": extra,
        "total_outgoing": head_qwords * 8 + extra,
    }


def probe_pages(rsp: int, size: int):
    if size < PAGE:
        return []
    target = (rsp - size) & ~(PAGE - 1)
    addr = rsp - PAGE
    touched = []
    while addr >= target:
        touched.append(addr)
        addr -= PAGE
    return touched


def runtime_arity():
    path = ROOT / "src/shared/runtime_abi.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    values = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        elif isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id == "RT_PROTOTYPES" and value:
                values = [v.value for v in value.elts if isinstance(v, ast.Constant)]
    rows = []
    for line in values:
        m = re.match(r"^([a-zA-Z]+)\s+(.+)$", line.strip())
        if not m:
            continue
        type_chars, names = m.groups()
        # The first character is the C return type (e.g. p for a pointer);
        # the remaining characters describe parameters.
        ret_type = type_chars[0]
        arg_types = type_chars[1:]
        arity = len(arg_types)
        for name in names.split():
            rows.append((arity, name, arg_types, ret_type))
    return rows


def main():
    mixed = "ifif"
    print("SysV mixed (i,f,i,f):")
    for row in sysv_callback(mixed):
        print(" ", row)
    assert [r[2] for r in sysv_callback(mixed)] == ["gp0", "xmm0", "gp1", "xmm1"]
    assert [r[3] for r in sysv_callback(mixed)] == [
        "gp0", "gp1", "gp2", "gp3"
    ]

    spill = "f" * 9 + "i" * 7
    spill_rows = sysv_callback(spill)
    print("SysV 9f+7i overflow sources:")
    print(" ", spill_rows[8])
    print(" ", spill_rows[15])
    assert spill_rows[8][2] == "in-stack[0]"
    assert spill_rows[15][2] == "in-stack[1]"
    assert spill_rows[6][3] == "out-stack[0]"
    assert spill_rows[15][3] == "out-stack[9]"

    print("Win positional mixed (i,f,i,f):")
    for row in win_callback(mixed):
        print(" ", row)
    assert [r[2] for r in win_callback(mixed)] == [
        "gp0", "xmm1", "gp2", "xmm3"
    ]

    geometry = win_struct_place([16, 24, 16], ret_size=24)
    print("Win hidden ret + 3 large struct args:", geometry)
    assert geometry["shadow_and_arg_bytes"] == 32
    assert geometry["hidden_save"] == 32
    assert geometry["copy_ranges"] == [(40, 56), (56, 80), (80, 96)]
    assert geometry["total_outgoing"] == 96

    probe_cases = [(0x1000, 4095), (0x1000, 4096), (0x1800, 4097), (0x2000, 12345)]
    print("Win page probe model:")
    for rsp, size in probe_cases:
        pages = probe_pages(rsp, size)
        low = rsp - size
        target = low & ~(PAGE - 1)
        minimum = f"{min(pages):#x}" if pages else "none"
        print(f"  rsp={rsp:#x} size={size}: touches={len(pages)} "
              f"min={minimum} target_low={low:#x}")
        if pages:
            # One touch anywhere in the final page is enough; the probe need
            # not touch the exact lowest byte.
            assert target <= low
            assert any((a & ~(PAGE - 1)) == target for a in pages)
            assert all((a & (PAGE - 1)) == (rsp & (PAGE - 1)) for a in pages)

    rows = runtime_arity()
    print(f"RT prototypes parsed: {len(rows)}")
    over6 = [r for r in rows if r[0] > 6]
    print(f"runtime entries with >6 typed args: {len(over6)}")
    for arity, name, arg_types, ret_type in sorted(over6, reverse=True)[:10]:
        print(" ", arity, name, f"args={arg_types}", f"ret={ret_type}")
    print("max arity:", max(r[0] for r in rows))


if __name__ == "__main__":
    main()
