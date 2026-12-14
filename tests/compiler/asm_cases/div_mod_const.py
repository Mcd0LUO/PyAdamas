# R31 asm3：常数除数的强度削减（2 的幂 sarq/andq、非幂魔数乘）
def f(a: int) -> int:
    return a // 2 + a % 2 * 10

def g(a: int) -> int:
    return a // 3 + a % 3 * 10

def h(a: int) -> int:
    return a // 10 * 100 + a % 10

def main() -> int:
    print(f(7))
    print(f(-7))
    print(g(100))
    print(g(-100))
    print(h(12345))
    print(h(-12345))
    return 0

main()
