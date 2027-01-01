# Exact-RC programs must not probe arbitrary 16-byte-aligned int keys (including
# INT64_MIN, INT64_MAX - 15, and 0x100000) as heap pointers in set[int]/dict[int, V].
vals: list[int] = [
    -9223372036854775807 - 1,
    -9223372036854775792,
    9223372036854775792,
    9223372036854775807,
    0x100000,
    -0x100000,
    0x10000000000,
    0x00007FFFFFFFFFE0,
    0,
    -1,
]

s: set[int] = set()
d: dict[int, int] = {}
idx: int = 0
for v in vals:
    s.add(v)
    d[v] = idx
    idx += 1

print(len(s), len(d))
all_ok: bool = True
for i in range(len(vals)):
    v = vals[i]
    if (v not in s) or (v not in d) or d[v] != i:
        all_ok = False
print(all_ok)

# Literal set and dict containing aligned boundary ints, plus membership miss and removal.
sl: set[int] = {-9223372036854775807 - 1, 0x100000}
print((-9223372036854775807 - 1) in sl, 0x200000 in sl)
s.remove(-9223372036854775807 - 1)
print((-9223372036854775807 - 1) in s, len(s))

# --- expect ---
# 10 10
# True
# True False
# False 9
