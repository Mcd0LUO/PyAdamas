def sum_list(xs: list[int]) -> int:
    t: int = 0
    for x in xs:
        t += x
    return t

def scaled(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        out.append(x * 3)
    return out

print(sum_list([1, 2, 3]))
print(sum_list(scaled([1, 2])))
