# Augmented assignment (+= / *=) on str / bytes: must behave as `s = s * n`, not in place.
#
# Bug (fixed): `lower_aug_assign` dispatched explicitly for list/set/dict/tuple but
# not for str/bytes -- they fell through to the generic `IrOp::Bin`, and backend gen_bin
# supports only Add for Str/Bytes; other operators emit `line("# unsupported string operator")`,
# emitting no instruction at all while still using dst -> garbage pointer -> segfault on print:
#     s = 'ab'; s *= 2; print(s)   -> check/build green, SIGSEGV at runtime
#     bytes had the same bug. Non-augmented `s = s * 2` uses expr_ops StrRepeat and always worked.
#
# Compare: python3 tests/run/aug_assign_str_bytes.py must match byte-for-byte.


def main() -> None:
    s = 'ab'
    s += 'cd'
    print(s)
    s *= 3
    print(s)

    b = b'xy'
    b += b'z'
    print(b)
    b *= 2
    print(b)

    # Empty string / zero repeat edge cases.
    empty = ''
    empty *= 5
    print(repr(empty))
    one = 'q'
    one *= 0
    print(repr(one))

    # Single character and non-ASCII.
    cjk = '中'
    cjk *= 3
    print(cjk)
    print(len(cjk))


main()

# --- expect ---
# abcd
# abcdabcdabcd
# b'xyz'
# b'xyzxyz'
# ''
# ''
# 中中中
# 3
