def rev_sum(xs: list[int]) -> int:
    s: int = 0
    for x in reversed(xs):
        s = s * 10 + x
    return s

def rev_chars(s0: str) -> str:
    out: str = ""
    for ch in reversed(s0):
        out = out + ch
    return out

def sorted_each(xs: list[int]) -> int:
    s: int = 0
    for x in sorted(xs):
        s = s * 10 + x
    return s

print(rev_sum([1, 2, 3]))
print(rev_chars("abc"))
print(sorted_each([30, 10, 20]))
