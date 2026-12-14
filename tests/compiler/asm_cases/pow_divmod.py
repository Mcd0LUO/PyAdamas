# R31 asm3：** 走 pa_pow_i64，与 // % 混合
def p2(n: int) -> int:
    return 2 ** n

def h(x: int) -> int:
    return (x ** 2) // 7 + (x ** 3) % 11

def main() -> int:
    print(p2(0))
    print(p2(10))
    print(h(3))
    print(h(5))
    print(3 ** 4)
    return 0

main()
