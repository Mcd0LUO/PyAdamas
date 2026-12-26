# iterate a list parameter inside a generator body (sequence/length/index in frame slots + cond rereads len)
def doubled(xs: list[int]):
    for x in xs:
        yield x * 2

def total(xs: list[int]) -> int:
    s: int = 0
    for v in doubled(xs):
        s += v
    return s

print(total([1, 2, 3]))
