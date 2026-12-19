def count_sum(xs: list[int]) -> int:
    s: int = 0
    for i, x in enumerate(xs):
        s = s + i * x
    return s

def start_at(xs: list[int]) -> int:
    s: int = 0
    for i, x in enumerate(xs, 100):
        s = s + i + x
    return s

def chars(s: str) -> str:
    out: str = ""
    for i, ch in enumerate(s):
        out = out + ch + str(i)
    return out

def single(d: dict[str, int]) -> int:
    c: int = 0
    for kv in enumerate(d):
        if kv[0] == 0:
            c = c + 1
    return c

print(count_sum([10, 20, 30]))
print(start_at([1, 2]))
print(chars("ab"))
print(single({"x": 1, "y": 2}))
