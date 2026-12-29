import sys


def main() -> None:
    print(chr(65), chr(0xE9), chr(0x4E2D), chr(0x1F600))
    print(ord(chr(65)), ord(chr(0x4E2D)))
    print(sys.intern("hello") == "hello", sys.intern("") == "")
    try:
        chr(-1)
    except ValueError as e:
        print("err1", str(e))
    try:
        chr(0x110000)
    except ValueError as e:
        print("err2", str(e))
    base: str = "abc" * 100
    parts: list[str] = []
    i: int = 0
    while i < 40:
        parts.append(base + str(i))
        i += 1
    joined: str = ",".join(parts)
    print(len(joined), joined.startswith("abcabcabca"), len(joined.split(",")))
    big: str = ("x" * 70 + " ") * 30
    toks: list[str] = big.split()
    print(len(toks), len(toks[0]), toks[-1] == "x" * 70)
    print(len("a" + "b" * 100), len(("\u00e9" * 200).split("\u00e9")))


main()
