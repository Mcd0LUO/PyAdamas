def pick(a: float, b: float) -> float:
    return a or b

def main() -> int:
    print(pick(0.0, 2.5))
    print(pick(1.5, 2.5))
    print(pick(0.0, 0.0))
    x: float = 0.0
    y: float = 0.0 - 3.25
    print(x or y)
    return 0

main()
