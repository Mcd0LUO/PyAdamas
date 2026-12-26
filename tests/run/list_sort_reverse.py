# `list.sort(reverse=)`.
#
# Previously reported `list.sort() key=/reverse= are not supported yet` (`sort()` itself worked).
# Implementation: `reverse=` accepts only literal True/False (same as `sorted`), reversing after sorting;
# `key=` still reports unsupported (reusing `sorted`'s key sort mechanism is left for later).
xs = [3, 1, 2]
xs.sort(reverse=True)
print(xs)

ys = [5, 2, 9]
ys.sort(reverse=False)
print(ys)

zs = [1]
zs.sort(reverse=True)
print(zs)

empty = []
empty.sort(reverse=True)
print(empty)

ws = ['b', 'a', 'c']
ws.sort(reverse=True)
print(ws)

# --- expect ---
# [3, 2, 1]
# [2, 5, 9]
# [1]
# []
# ['c', 'b', 'a']
