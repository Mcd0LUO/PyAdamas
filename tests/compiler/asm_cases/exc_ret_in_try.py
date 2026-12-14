def f(x: int) -> int:
    try:
        if x > 0:
            return 1
        raise ValueError("neg")
    except ValueError:
        return 2

def main() -> int:
    print(f(5))
    print(f(-5))
    return 0

main()
