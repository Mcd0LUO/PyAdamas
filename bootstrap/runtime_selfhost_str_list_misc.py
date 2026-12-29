def main() -> None:
    print("a::b::c".partition("::"))
    print("a::b::c".rpartition("::"))
    print("hello".partition("::"))
    print("hello".rpartition("::"))
    a: list[int] = [1, 2, 3]
    b: list[int] = [4, 5, 6]
    print(list(zip(a, b, strict=True)))
    c: list[int] = [7, 8]
    try:
        print(list(zip(a, c, strict=True)))
    except ValueError as e:
        print("zip_err", len(str(e)) > 0)


main()
