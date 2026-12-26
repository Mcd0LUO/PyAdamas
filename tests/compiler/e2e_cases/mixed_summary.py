# mixed: int list + float stats + str output
def mean(xs: list[int]) -> float:
    s: int = 0
    for x in xs:
        s += x
    return float(s) / float(len(xs))

def report(name: str, xs: list[int]) -> str:
    out: str = name
    out += " len="
    out += str(len(xs))
    return out

xs: list[int] = [2, 4, 6, 8]
print(mean(xs))
print(report("xs", xs))
print(report("pairs", [1, 2]))
m: float = mean(xs)
total: float = 0.0
for x in xs:
    total += float(x)
print(total)
print(m * 2.0)
print(int(total) // len(xs))
