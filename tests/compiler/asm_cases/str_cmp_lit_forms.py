def main() -> int:
    a: str = "ab"
    b: bool = a == "ab"
    if b:
        print(1)
    if "ab" == a:
        print(2)
    if a != "xy":
        print(3)
    if "xy" != a:
        print(4)
    if a == "abcd":
        print(5)
    if a != "":
        print(6)
    if a == "":
        print(7)
    return 0

main()
