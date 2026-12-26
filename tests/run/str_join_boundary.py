# str.join boundaries and shapes: empty list / single element / multi-char elements / non-empty separator / single-char element list.
# Covers the runtime "empty separator single-pass fill" fast path (without benchmark-name special cases).

def join_all(parts: list[str], sep: str) -> str:
    return sep.join(parts)

cases = [
    ([], ""),
    ([], "-"),
    (["a"], ""),
    (["abc"], ""),
    (["a", "b", "c"], ""),
    (["", "", "x", ""], ""),
    (["aa", "bbb", "c", "dddd"], "--"),
    (["a", "b", "c"], ","),
    (["x" * 40, "y" * 40], ""),
    (["0123456789" * 5, "", "abcdefghijklmnop"], "::"),
]

total = 0
for parts, sep in cases:
    out = join_all(parts, sep)
    total += len(out)
    print(len(out), out)
print(total)

# Build parts in a loop then join (the str_build shape).
acc = []
for i in range(12):
    acc.append(str(i % 10))
print(join_all(acc, ""))
print(join_all(acc, "|"))

# --- expect ---
# 0 
# 0 
# 1 a
# 3 abc
# 3 abc
# 1 x
# 16 aa--bbb--c--dddd
# 5 a,b,c
# 80 xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy
# 70 01234567890123456789012345678901234567890123456789::::abcdefghijklmnop
# 179
# 012345678901
# 0|1|2|3|4|5|6|7|8|9|0|1
