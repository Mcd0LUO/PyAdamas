def main() -> None:
    a: list[int] = [1, 2, 3]
    b: list[str] = ["x", "y"]
    print(list(enumerate(a)))
    print(list(enumerate(a, 10)))
    print(list(zip(a, b)))
    print(list(zip([1, 2], [3, 4], [5, 6])))
    try:
        print(list(zip(a, b, strict=True)))
    except ValueError:
        print("zip2_err")


main()
