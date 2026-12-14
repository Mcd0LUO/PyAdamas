# R31 asm3：四种符号组合的 floor 除法 / 取模（CPython 语义）
def q(a: int, b: int) -> int:
    return a // b

def r(a: int, b: int) -> int:
    return a % b

def main() -> int:
    print(q(7, 2))
    print(q(-7, 2))
    print(q(7, -2))
    print(q(-7, -2))
    print(r(7, 2))
    print(r(-7, 2))
    print(r(7, -2))
    print(r(-7, -2))
    print(q(1, 3))
    print(r(1, 3))
    return 0

main()
