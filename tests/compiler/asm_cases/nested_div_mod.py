# non-negativity propagation of % result ((x % 10) % 7 takes mulhi fast path)
def f(x: int) -> int:
    return (x % 10) % 7 + (x % 100) // 9

def g(a: int, b: int) -> int:
    return (a // b) % b + (a % b) // 2

def main() -> int:
    print(f(1234))
    print(f(-1234))
    print(g(100, 7))
    print(g(-100, 7))
    return 0

main()
