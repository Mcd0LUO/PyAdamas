# recursive gcd using % (self-recursion prologue guard + call)
def gcd(a: int, b: int) -> int:
    if b == 0:
        return a
    return gcd(b, a % b)

def lcm(a: int, b: int) -> int:
    return a // gcd(a, b) * b

def main() -> int:
    print(gcd(48, 18))
    print(gcd(17, 5))
    print(gcd(100, 75))
    print(lcm(21, 6))
    return 0

main()
