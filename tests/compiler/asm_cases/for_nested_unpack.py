def walk(pairs: list[tuple[int, int]]) -> int:
    s: int = 0
    for idx, (x, y) in enumerate(pairs):
        s = s + idx + x * y
    return s

print(walk([(1, 2), (3, 4)]))
