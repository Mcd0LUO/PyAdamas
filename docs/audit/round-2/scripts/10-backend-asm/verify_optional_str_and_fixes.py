"""Round-2 static/semantic checks for audit partition 10.

This script only uses the CPython standard library and reads source text.
It does not import the PyAdamas compiler and does not build anything.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(r"D:\code\py\PyAdamas")
FILES = {
    "op_eq": ROOT / "src/lower/op_eq.py",
    "op_a": ROOT / "src/lower/op_a.py",
    "emit": ROOT / "src/backend/emit.py",
    "emit_alu": ROOT / "src/backend/emit_alu.py",
    "analysis": ROOT / "src/backend/analysis.py",
    "parse": ROOT / "src/backend/parse.py",
    "irfast": ROOT / "src/driver/irfast.py",
}


def lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def find_line(ls: list[str], needle: str) -> int | None:
    for i, line in enumerate(ls, 1):
        if needle in line:
            return i
    return None


def section(ls: list[str], start: str, end: str) -> list[str]:
    begin = next((i for i, x in enumerate(ls) if start in x), None)
    if begin is None:
        return []
    finish = next((i for i in range(begin + 1, len(ls)) if end in ls[i]), len(ls))
    return ls[begin:finish]


print("== CPython semantics ==")
print("None == 'a':", None == "a")
print("None != 'a':", None != "a")
print("None == None:", None == None)  # noqa: E711
try:
    None < "a"  # type: ignore[operator]
except TypeError as exc:
    print("None < 'a' raises TypeError:", exc)

v = float("1e999")
max_finite = 1.7976931348623157e308
print("float('1e999') =", v)
print("isnan check:", v != v, "; overflow bound check:", v > max_finite)

print("\n== source locations ==")
src = {k: "\n".join(lines(p)) for k, p in FILES.items()}
nrm = {k: norm(v) for k, v in src.items()}

checks: list[tuple[str, bool, str]] = []

# First-round P2-1: canonical parser now rejects missing RHS; analysis skips -1.
parse_fail = find_line(lines(FILES["parse"]), 'fail("missing value in " + opn')
checks.append((
    "parse.py rejects missing index.set RHS",
    parse_fail is not None,
    f"line={parse_fail}",
))
analysis_guard = find_line(lines(FILES["analysis"]), "if u < 0:")
checks.append((
    "analysis.py skips negative vreg uses",
    analysis_guard is not None,
    f"line={analysis_guard}",
))
irfast_default = find_line(lines(FILES["irfast"]), "val: int = -1")
checks.append((
    "irfast.py still defaults missing RHS to -1",
    irfast_default is not None,
    f"line={irfast_default}",
))

# First-round P2-2: finite/overflow check before exponent normalization.
finite_check = find_line(
    lines(FILES["analysis"]),
    'if x != x or x > 1.7976931348623157e308:',
)
checks.append((
    "f64_bits rejects NaN/overflow before loop",
    finite_check is not None,
    f"line={finite_check}",
))

# New P1 candidate: lower recognizes one optional side, but not both.
opt_fn = section(lines(FILES["op_eq"]), "def gen_str_cross_eq_v", "def gen_eq_ne")
opt_norm = norm("\n".join(opt_fn))
one_side = (
    "if l_like and r_opt == 1" in opt_norm
    and "if l_opt == 1 and r_like" in opt_norm
)
both_opt = "l_opt == 1 and r_opt == 1" in opt_norm
checks.append((
    "gen_str_cross_eq_v handles optional x concrete y and reverse",
    one_side,
    "two one-sided branches present",
))
checks.append((
    "gen_str_cross_eq_v has explicit both-optional branch",
    both_opt,
    "absent" if not both_opt else "present",
))

# Ordering is explicitly rejected unless both static types are exact str/bytes.
order_fn = section(lines(FILES["op_a"]), "def gen_compare", "def gen_contains")
order_norm = norm("\n".join(order_fn))
order_exact = 'if lt == IR_STR or rt == IR_STR' in order_norm
order_reject = 'if lt != IR_STR or rt != IR_STR' in order_norm
checks.append((
    "ordering lower only admits exact str/bytes and rejects union",
    order_exact and order_reject,
    f"exact={order_exact}, reject={order_reject}",
))

# Backend widened Optional dispatch and unsafe length/data access.
emit_branch = section(
    lines(FILES["emit"]), "def gen_cmp_branch", "def gen_branch"
)
branch_norm = norm("\n".join(emit_branch))
checks.append((
    "emit.gen_cmp_branch routes Optional string-like operands",
    '"str | None"' in branch_norm and 'gen_cmp_branch_str' in branch_norm,
    "widened branch present",
))
gen_cmp = section(
    lines(FILES["emit_alu"]), "def gen_cmp(", "def can_fuse_branch_f"
)
gen_cmp_norm = norm("\n".join(gen_cmp))
checks.append((
    "emit_alu.gen_cmp routes Optional string-like operands",
    '"str | None"' in gen_cmp_norm and "gen_cmp_str(st, f, ins)" in gen_cmp_norm,
    "widened branch present",
))
generic_str = section(
    lines(FILES["emit_alu"]), "def gen_cmp_str", "def can_fuse_branch_f"
)
generic_text = "\n".join(generic_str)
length_deref = 'emit2(st, "cmpq", "$1", "8(" + a0 + ")")' in generic_text
null_guard = 'testq' in generic_text and "$0" in generic_text and "a0" in generic_text
checks.append((
    "generic gen_cmp_str reads length without explicit NULL test",
    length_deref and not null_guard,
    f"length_deref={length_deref}, obvious_null_test={null_guard}",
))

for name, ok, detail in checks:
    print(f"[{'PASS' if ok else 'FAIL'}] {name} ({detail})")

print("\n== relevant generic compare block ==")
for i, line in enumerate(generic_str, 980):
    if 1068 <= i <= 1093:
        print(f"{i}: {line}")
