def main() -> None:
    print([
        b"",
        b"hello\t\n\r\\world",
        b"it's ok",
        b"both '\" quotes",
        b"\x00\x01\x1f\x7f\x80\xff",
    ])


main()
