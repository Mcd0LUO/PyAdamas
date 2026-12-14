def f(x: int) -> int:
    if x == 3:
        raise RuntimeError("three")
    return x * 2

def main() -> int:
    i: int = 0
    while i < 5:
        try:
            print(f(i))
        except RuntimeError:
            print(19)
        i += 1
    return 0

main()
