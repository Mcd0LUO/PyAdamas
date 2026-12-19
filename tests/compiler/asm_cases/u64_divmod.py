def main() -> int:
    a: u64 = 100
    b: u64 = 7
    print(a // b)
    print(a % b)
    c: u64 = 18446744073709551615
    d: u64 = 2
    print(c // d)
    print(c % d)
    e: u64 = 12345678901234567890
    f: u64 = 1000
    print(e // f)
    print(e % f)
    return 0

main()
