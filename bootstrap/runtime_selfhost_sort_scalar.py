# CPython oracle for P1-2a scalar integer sorting and min/max(key=) fast paths.
def make_seq(n: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < n:
        out.append(((i * 37 + 13) % 19) - 9)
        i += 1
    return out


def check_len(n: int) -> None:
    a = make_seq(n)
    b = sorted(a)
    a.sort()
    print(n, a == b, a)


lengths: list[int] = [0, 1, 2, 7, 8, 9, 64]
for n in lengths:
    check_len(n)

big: list[int] = make_seq(257)
big_s = sorted(big)
big.sort()
print(257, big == big_s, big[0], big[128], big[256])

edges: list[int] = [
    9223372036854775807,
    0,
    -1,
    1,
    -9223372036854775808,
    42,
    42,
    -1,
    0,
    -9223372036854775808,
    9223372036854775807,
]
edges_s = sorted(edges)
edges.sort()
print(edges == edges_s, edges)

rev: list[int] = [3, 1, 4, 1, 5, 9, 2, 6, 5, 3]
rev.sort(reverse=True)
print(rev)

# min/max(key=len) including tie-breaking (first occurrence wins).
words: list[str] = ["bb", "a", "ccc", "d", "eee", "ff", "g", "hhh", "ii"]
print(min(words, key=len), max(words, key=len))

empty: list[str] = []
try:
    print(min(empty, key=len))
except ValueError as e:
    print("min_err", len(str(e)) > 0)
try:
    print(max(empty, key=len))
except ValueError as e:
    print("max_err", len(str(e)) > 0)
