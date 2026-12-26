# print multiple args + mixed expressions (print(int) grouped block)
def calc(a: int, b: int) -> int:
    return (a + b) * (a - b) // 3

def main() -> int:
    x: int = 17
    y: int = 5
    print(x // y, x % y, x & y, x | y, x ^ y)
    print(calc(x, y), calc(y, x))
    print(x << 2, x >> 1)
    return 0

main()
