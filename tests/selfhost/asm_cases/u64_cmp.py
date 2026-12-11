def main() -> int:
    a: u64 = 1
    b: u64 = 18446744073709551615
    if a < b:
        print(1)
    if b > a:
        print(2)
    return 0

main()
