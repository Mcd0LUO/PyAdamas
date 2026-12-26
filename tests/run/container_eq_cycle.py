# Container equality: self-referential containers must not blow the comparison stack.
#
# Background: when one side's element type is unknown, lower_container_eq lowers both to all-'x' chains,
# so runtime unknown_kind_value_eq recursively compares child containers by content. Without a depth limit
# `a.append(b); b.append(a); a == b` overflows the stack (ASan stack-overflow;
# earlier builds fell back to pointer comparison and returned False without crashing).
#
# Criterion: no crash + conservative False result.
# Intentional difference from CPython: CPython raises RecursionError for self-referential list equality,
# PyAdamas has no interpreter recursion counter, so it prefers a conservative not-equal over crashing;
# this difference is documented in docs/reference/compatibility.md; this case does not byte-compare with CPython.


def cycle_eq() -> None:
    a: list = []
    b: list = []
    a.append(b)
    b.append(a)
    print('cycle', a == b)


def self_cycle() -> None:
    # Self-reference + compare with itself: must take the a == a fast path and must not recurse either.
    c: list = []
    c.append(c)
    print('self', c == c)


cycle_eq()
self_cycle()

# --- expect ---
# cycle False
# self True
