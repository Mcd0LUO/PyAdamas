# heapq cross-module sorting: nlargest/nsmallest in stdlib/heapq.py take a bare list,
# whose type hole is frozen at separate compilation and is always list[unknown] -- uses unknown-domain sort family dispatch.
#
# This is the kind 3 (permissive) path: 0 counts as numeric family.
# Before the fix any input containing 0 raised
#   TypeError: '<' not supported between instances of 'int' and 'object'
# (CPython sorts normally).
#
# Comparison: python3 tests/run/heapq_cross_module_sort.py is byte-identical.


import heapq


# Elements contain 0 and are built by a loop (not literals; static type cannot be inferred).
values: list[int] = []
for i in range(6):
    values.append((i * 37) % 1000)
print(heapq.nlargest(3, values))
print(heapq.nsmallest(2, values))


zero_first: list[int] = [0, 3, 1, 2]
print(heapq.nlargest(2, zero_first))
print(heapq.nsmallest(2, zero_first))


words: list[str] = ['pear', 'apple', 'fig']
print(heapq.nlargest(2, words))


# heapq.merge is vararg + cross-module (the hardest tier); values just need to be correct (CPython returns a generator).
def merged_ok() -> list:
    from heapq import merge
    a: list[int] = [1, 3, 5]
    b: list[int] = [2, 4, 6]
    return merge(a, b)


print(merged_ok())

# --- expect ---
# [185, 148, 111]
# [0, 37]
# [3, 2]
# [0, 1]
# ['pear', 'fig']
# [1, 2, 3, 4, 5, 6]
