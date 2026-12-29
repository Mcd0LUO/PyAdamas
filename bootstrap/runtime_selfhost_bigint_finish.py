def main() -> None:
    z = 1000000000000000000000000000000 - 1000000000000000000000000000000
    a = 123456789012345678901234567890
    b = 98765432109876543210
    one = 1000000000000000000000000000000 // 1000000000000000000000000000000
    print(int(a == a), int(a == b), int(bool(a)), int(bool(z)))
    print(~z, ~(one * 41), ~(one * -42))
    print((one * 3) ** (one * 40))
    print(pow(one * 7, one * 100, one * 1000000007))
    print(pow(one * 7, one * 5, one * -13))
    print(round(one * 1250, -2), round(one * 1350, -2),
          round(one * -1250, -2), round(a, -5))


main()
