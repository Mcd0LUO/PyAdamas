def main() -> None:
    print(f"{1234567.89:,.2f}")
    print(f"{1234567890123456789012345:,d}")
    print(f"{'hi':>6s}|{'é':<3s}")
    print("%05d %#06x %.2f %s" % (-7, 26, 3.14159, "ok"))
    xs: list[object] = [0, 1, "", "a", None, True, False]
    for x in xs:
        print(int(bool(x)))


main()
