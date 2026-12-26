# % 10 / // 10 in a while loop (digit sum)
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
