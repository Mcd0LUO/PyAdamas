def main() -> int:
    n: int = 200
    a: list[float] = [0.0] * n
    i: int = 0
    while i < n:
        a[i] = float(i) * 0.5
        i += 1
    s: float = 0.0
    j: int = 0
    while j < n:
        s = s + a[j]
        j += 1
    print(s)
    return 0

main()
