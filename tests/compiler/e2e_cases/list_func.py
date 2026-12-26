# list params / list return / multi-function cooperation
def total(xs: list[int]) -> int:
    s: int = 0
    for x in xs:
        s += x
    return s

def dot(a: list[int], b: list[int]) -> int:
    s: int = 0
    i: int = 0
    while i < len(a):
        s += a[i] * b[i]
        i += 1
    return s

def doubled(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        out.append(x * 2)
    return out

xs: list[int] = [1, 2, 3]
print(total(xs))
print(dot(xs, [4, 5, 6]))
print(total(doubled(xs)))
