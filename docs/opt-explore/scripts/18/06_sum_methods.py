def summarize(xs: list[int]) -> int:
    total = sum(xs)
    ys: list[int] = []
    for x in xs:
        ys.append(x * 2)
    return total + len(ys)


def main() -> None:
    print(summarize([1, 2, 3, 4]))
