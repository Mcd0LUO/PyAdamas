def clone(xs: list[int]) -> list[int]:
    ys: list[int] = list(xs)
    ys.append(9)
    return ys

def main() -> int:
    a: list[int] = [1, 2]
    b: list[int] = clone(a)
    print(len(b))
    print(b[2])
    print(len(a))
    return 0

main()
