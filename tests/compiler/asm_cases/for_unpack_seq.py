def pair_sum(pairs: list[tuple[int, int]]) -> int:
    s: int = 0
    for a, b in pairs:
        s = s + a * b
    return s

def first_hit(pairs: list[tuple[str, int]]) -> str:
    for name, n in pairs:
        if n > 10:
            return name
    else:
        return "none"

print(pair_sum([(1, 2), (3, 4), (5, 6)]))
print(first_hit([("a", 1), ("b", 20), ("c", 30)]))
print(first_hit([("a", 1), ("b", 2)]))
