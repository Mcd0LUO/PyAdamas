def main() -> None:
    print(str(0.0), str(-0.0), str(1.0), str(-42.0))
    print(str(0.1 + 0.2), str(1e-5), str(1e16), str(1e17))
    print(str(3.141592653589793), str(0.0001), str(0.00001))
    print(float.fromhex("0x1.8p+0"), float.fromhex("-0x1.2p+1  "))


main()
