# Unsigned sorting of u64 lists.
# sort()/sorted()/min/max compare u64 elements unsigned (bit patterns >= 2^63 look negative as int64,
# so sort used signed comparison before and got it wrong; min/max via IR Cmp were already correct).
# Comparator dispatches by element type: sort_kind adds 5=u64, container descriptor adds 'u';
# other types (int/narrow fixed-width/float/str/tuple) sorting paths are unchanged.
# sorted(key=): key functions annotated -> u64 and the identity lambda (lambda x: x) sort unsigned;
# non-identity unannotated key functions have unknown key domain, falling back to machine-word compare (existing limit, see landing section 6).
# This test matches CPython byte-for-byte (future annotations + cast_u64 wrap stub).

l: list[u64] = [18446744073709551615, 1, 9223372036854775808, 5, 9223372036854775807, 0]
l.sort()
print(l)
print(sorted(l, reverse=True))
print(min(l), max(l))
m: list[u64] = [18446744073709551615, 9223372036854775808, 2, 18446744073709551614]
print(sorted(m))
print(sorted(m, key=lambda x: x))
# Stability: equal keys keep original order (tuple elements built via cast, u64 keys)
pairs: list[tuple[u64, int]] = [(cast_u64(-1), 1), (cast_u64(-9223372036854775807 - 1), 2), (cast_u64(-1), 3), (cast_u64(1), 4)]
print(sorted(pairs))
def first(p: tuple[u64, int]) -> u64:
    return p[0]
print(sorted(pairs, key=first))
# u64 in nested containers (inner declared with annotation)
a: list[u64] = [18446744073709551615]
b: list[u64] = [9223372036854775808]
c: list[u64] = [1]
nl: list[list[u64]] = [a, b, c]
print(sorted(nl))
# Other types unaffected
i: list[int] = [3, -1, 2]
i.sort()
print(i)
u8: list[u8] = [255, 1, 128]
u8.sort()
print(u8)
i8: list[i8] = [-128, 127, 0]
i8.sort()
print(i8)
f: list[float] = [2.5, -1.0, 0.0]
f.sort()
print(f)
s: list[str] = ["b", "a", "c"]
s.sort()
print(s)
t: list[tuple[int, str]] = [(2, "b"), (1, "a"), (2, "a")]
print(sorted(t))
# Large list (triggers timsort merge path, >64 elements)
big: list[u64] = []
k: u64 = 0
while k < 200:
    big.append(18446744073709551615 - k * 7)
    k += 1
big.sort()
print(big[0], big[1], big[199], len(big))
print(sorted(big, reverse=True)[0])
# --- expect ---
# [0, 1, 5, 9223372036854775807, 9223372036854775808, 18446744073709551615]
# [18446744073709551615, 9223372036854775808, 9223372036854775807, 5, 1, 0]
# 0 18446744073709551615
# [2, 9223372036854775808, 18446744073709551614, 18446744073709551615]
# [2, 9223372036854775808, 18446744073709551614, 18446744073709551615]
# [(1, 4), (9223372036854775808, 2), (18446744073709551615, 1), (18446744073709551615, 3)]
# [(1, 4), (9223372036854775808, 2), (18446744073709551615, 1), (18446744073709551615, 3)]
# [[1], [9223372036854775808], [18446744073709551615]]
# [-1, 2, 3]
# [1, 128, 255]
# [-128, 0, 127]
# [-1.0, 0.0, 2.5]
# ['a', 'b', 'c']
# [(1, 'a'), (2, 'a'), (2, 'b')]
# 18446744073709550222 18446744073709550229 18446744073709551615 200
# 18446744073709551615
