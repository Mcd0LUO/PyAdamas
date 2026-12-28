def main() -> None:
    a = 1234567890123456789012345678901234567890
    b = 987654321098765432109876543210
    small = 999999937
    print(a // small, a % small)
    print((-a) // small, (-a) % small)
    print(a // (-small), a % (-small))
    print((-a) // (-small), (-a) % (-small))
    print(a // b, a % b)
    print((-a) // b, (-a) % b)
    print(a & b, a | b, a ^ b)
    print((-a) & b, (-a) | b, (-a) ^ b)
    print((-a) & (-b), (-a) | (-b), (-a) ^ (-b))
    print(a << 0, a << 1, a << 37, (-a) << 65)
    print(a >> 0, a >> 1, a >> 37, (-a) >> 37, (-a) >> 200)
    print(bin(a), oct(a), hex(a))
    print(bin(-a), oct(-a), hex(-a))
    print(bin(0), oct(0), hex(0))


main()
