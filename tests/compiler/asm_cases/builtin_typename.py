# B13 canonical：type(x) 产物与类型名当值（type 对象）的相等比较。
def main() -> int:
    print(type(5) == int, type("s") == int)
    print(type(5) == int, type(2.5) == float)
    print(type(True) == bool, type(b"z") == bytes)
    print(type(5) != str, type(5) != int)
    return 0

main()
