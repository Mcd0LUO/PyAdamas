# R31 asm3：变量除数的 // 与 %（通用 idivq + floor/mod 修正序列）
def dm(a: int, b: int) -> int:
    return a // b * 100 + a % b

def main() -> int:
    print(dm(17, 5))
    print(dm(-17, 5))
    print(dm(17, -5))
    print(dm(-17, -5))
    print(dm(0, 7))
    return 0

main()
