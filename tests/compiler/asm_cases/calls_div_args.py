# call arguments are // % expressions, return value feeds further division
def sumsq(a: int, b: int) -> int:
    return a * a + b * b

def scale(x: int, d: int) -> int:
    return x // d

def main() -> int:
    print(sumsq(17 // 3, 17 % 3))
    print(scale(sumsq(5, 12), 5))
    print(scale(240, 3 + 4))
    return 0

main()
