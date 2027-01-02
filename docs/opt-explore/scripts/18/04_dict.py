def bump(d: dict[str, int], key: str, n: int) -> int:
    i: int = 0
    while i < n:
        d[key] = d.get(key, 0) + 1
        i += 1
    return d[key]


def main() -> None:
    d: dict[str, int] = {}
    print(bump(d, "x", 10))
