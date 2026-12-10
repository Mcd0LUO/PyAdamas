# R31 asm3：Collatz（x % 2 / x // 2 与 while）
def steps(n: int) -> int:
    c: int = 0
    x: int = n
    while x != 1:
        if x % 2 == 0:
            x = x // 2
        else:
            x = 3 * x + 1
        c += 1
    return c

def main() -> int:
    print(steps(1))
    print(steps(6))
    print(steps(27))
    return 0

main()
