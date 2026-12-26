# AugAssign all operators (+= -= *= //= %= &= |= ^= <<= >>=)
def ops(x: int) -> int:
    r: int = x
    r += 10
    r -= 3
    r *= 2
    r //= 5
    r %= 100
    r &= 255
    r |= 16
    r ^= 7
    r <<= 1
    r >>= 1
    return r

def main() -> int:
    print(ops(7))
    print(ops(0))
    print(ops(-4))
    print(ops(1234))
    return 0

main()
