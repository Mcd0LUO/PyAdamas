# Two companion regressions for unknown-domain len():
#   (1) length semantics must be **code point count**, not byte count;
#   (2) unknown len is a runtime call; block-local temp registers (r8/r9) at call site must be protected.
#
# Background: adding runtime pa_any_len for the len(7) segfault fix had two omissions:
#   (1) used pa_len_bytes (+8 byte count) instead of pub (+0 code point count),
#       so len of a CJK string gave 6, static path gave 2 -- two answers for the same object;
#   (2) after codegen switched to `call pa_any_len`, `IrOp::Len` stayed in
#      `regalloc_temp.cpp`'s "no call instruction" whitelist, block-local temps r8/r9
#      were neither spilled nor masked at call site, silently clobbered by pa_any_len call chain
#      (GDB measured r9: 0x29 -> 0x...d000) -> later dereferenced live value as pointer.
#
# Comparison: python3 tests/run/unknown_len_semantics.py matches byte-for-byte.


def length(x) -> int:
    return len(x)


def compute(a: int, b: int, g) -> int:
    # result of a*b must stay live across len(g) call -- exactly the shape where r9 was clobbered.
    return a * b + len(g)


def main() -> None:
    # first let list call length once, so param degrades to unknown.
    print('list', length([1, 2, 3]))

    # (1) code point count: non-ASCII code points != byte count.
    print('ascii', length('abc'))
    print('cjk', length('中文'))
    print('cjk3', length('中文字'))
    print('mixed', length('a中b'))

    # (2) block-local temp survives across call.
    items: list[int] = [0, 0, 0, 0]
    print('compute', compute(5, 7, items))
    print('compute2', compute(3, 4, items))


main()

# --- expect ---
# list 3
# ascii 3
# cjk 2
# cjk3 3
# mixed 3
# compute 39
# compute2 16
