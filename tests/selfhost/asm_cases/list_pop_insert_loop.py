def main() -> int:
    xs: list[int] = []
    i: int = 0
    while i < 4:
        xs.append(i * i)
        i += 1
    while len(xs) > 1:
        xs.pop()
    xs.insert(0, 100)
    print(len(xs))
    print(xs[0])
    print(xs[1])
    return 0

main()
