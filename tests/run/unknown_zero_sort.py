# Integer 0 in unknown-domain sorting: lenient vs strict two modes.
#
# Background: in the unknown domain integer 0 and None are the **same machine word**
# (docs/reference/compatibility.md "None and 0 share one representation"), indistinguishable at runtime. So sort family determination
# needs a compile-time switch:
#   - kind 3 (lenient): static element type truly cannot be inferred (including cross-module signature degradation) -> 0 counts as numeric,
#     otherwise list[int] degrading to list[unknown] could never sort when 0 is present;
#   - kind 6 (strict): static element type is Optional[...]/None (real None is possible)
#     -> 0 counts as OTHER, matching CPython's "None and int are not comparable".
#
# Parity: python3 tests/run/unknown_zero_sort.py matches byte for byte.


def sort_any(xs: list) -> list:      # bare list -> elements are holes; after degradation uses kind 3
    return sorted(xs)


print(sort_any([0, 3, 1, 2]))


import heapq


# Cross-module: heapq.nlargest's parameter is a bare list; the hole is frozen on the stdlib side, uses kind 3.
b: list[int] = []
for i in range(6):
    b.append(i)
print(heapq.nlargest(3, b))
print(heapq.nsmallest(2, b))


# The typed path was always correct; pinned here to prevent regression.
d: list[int] = [0, 3, 1, 2]
print(sorted(d))
d.sort()
print(d)


def neg(x: int) -> int:
    return 0 - x


print(sorted(d, key=neg))

# --- expect ---
# [0, 1, 2, 3]
# [5, 4, 3]
# [0, 1]
# [0, 1, 2, 3]
# [0, 1, 2, 3]
# [3, 2, 1, 0]
