def main() -> int:
    a: u64 = 18446744073709551615
    b: u64 = 3
    print(a >> b)
    c: u64 = 9223372036854775808
    d: u64 = 1
    print(c >> d)
    e: u64 = 12345
    f: u64 = 3
    print(e << f)
    return 0

main()
