def show_err(kind: int, arg: object) -> None:
    try:
        if kind == 0:
            print(b"a".decode(arg))
        elif kind == 1:
            print("a".encode(arg))
        elif kind == 2:
            print("a".encode("utf-8", arg))
        else:
            print(b"a".decode("utf-8", arg))
    except TypeError as e:
        print("err", kind, str(e))


def main() -> None:
    print("hello".encode())
    print("caf\u00e9".encode())
    print("\u4e2d\u6587".encode())
    print(len("caf\u00e9".encode()), "caf\u00e9".encode().hex())
    print(len("\u4e2d\u6587".encode()), "\u4e2d\u6587".encode().hex())
    print("plain".encode("utf-8"))
    show_err(0, 123)
    show_err(0, None)
    show_err(0, True)
    show_err(0, 1.5)
    show_err(1, 123)
    show_err(1, None)
    show_err(2, 123)
    show_err(3, 123)
    show_err(3, None)


main()
