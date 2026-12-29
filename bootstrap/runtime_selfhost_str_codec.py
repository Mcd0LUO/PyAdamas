def main() -> None:
    print(b"".decode("utf-8"))
    print(b"hello ascii".decode("utf-8"))
    print(b"hello ascii".decode("us-ascii"))
    print(b"hello ascii".decode("iso_8859-1"))
    print(b"caf\xe9".decode("latin-1"))
    print("caf\u00e9 \u4e2d\u6587".encode("utf-8").decode("utf-8"))
    print(b"bad\xff\xfeok".decode("utf-8", "replace"))
    print(b"bad\xff\xfeok".decode("utf-8", "ignore"))
    print(b"hi\x80!".decode("ascii", "replace"))
    print(b"hi\x80!".decode("ascii", "ignore"))
    print("plain".encode("ascii").decode("ascii"))
    print("plain".encode("latin1").decode("l1"))
    try:
        print(b"\xff".decode("utf-8"))
    except ValueError as e:
        print("dec_err", len(str(e)) > 0)
    try:
        print(b"a".decode("no-such-codec"))
    except LookupError as e:
        print("lookup_err", len(str(e)) > 0)


main()
