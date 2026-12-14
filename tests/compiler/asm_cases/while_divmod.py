# R31 asm3：while 循环里的 % 10 / // 10（数字和）
def sum_digits(n: int) -> int:
    s: int = 0
    x: int = n
    while x > 0:
        s += x % 10
        x = x // 10
    return s

def main() -> int:
    print(sum_digits(0))
    print(sum_digits(9))
    print(sum_digits(12345))
    print(sum_digits(999999))
    return 0

main()
