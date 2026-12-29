def main() -> None:
    a = 12345678901234567890123456789012345678901234567890
    b = 987654321098765432109876543210
    one = 1000000000000000000000000000000 // 1000000000000000000000000000000
    big_shift = one << 1200
    print(a / b, (-a) / b, a / (-b), (-a) / (-b))
    print(b / a, 0 / (-b), (-one) / (one << 1074), one / (one << 1075))
    print(float(a), float(-a), float(b), float(one << 53), float((one << 53) + 1))
    print(float((one << 64) + 1), float((one << 100) + (one << 35)))
    print(a < 1.0e50, a > 1.0e50, (-a) < -1.0e49, (-a) > -1.0e50)
    print(big_shift / (one << 1000), (one << 1000) / big_shift)
    print(big_shift / (one << 1025), (one << 1025) / big_shift)
    print(float(one << 1000), float(-one << 1000))


main()
