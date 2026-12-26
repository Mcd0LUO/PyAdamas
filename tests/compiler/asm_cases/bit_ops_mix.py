# bit ops & | ^ and << >> (shift count via %cl)
def mix(a: int, b: int) -> int:
    return (a & b) + (a | b) + (a ^ b)

def shift(x: int, n: int) -> int:
    return (x << n) + ((x * 32) >> n)

def main() -> int:
    print(mix(12, 10))
    print(mix(-12, 10))
    print(shift(3, 4))
    print(shift(100, 2))
    return 0

main()
