import string


def split_read_only(text: str) -> int:
    parts: list[str] = text.split(",")
    return len(parts)


def split_written(text: str) -> str:
    parts: list[str] = text.split(",")
    if len(parts) > 1:
        parts[1] = parts[1] + "!"
    return "|".join(parts)


def iterate_chars(text: str) -> int:
    total: int = 0
    for ch in text:
        total += len(ch)
    return total


def main() -> None:
    print(len("abc"), len("h\u00e9llo"), len("\u4e2d\u6587"), len(""))
    text: str = "a\u00e9\u4e2db"
    print(text[0], text[1], text[2], text[3])
    print(text[-1], text[-2], text[-3], text[-4])
    out: str = ""
    for ch in text:
        out = out + ch + "."
    print(out, iterate_chars(text))
    print("a b  c".split())
    print("  x y  ".split(None, 1))
    print("a,b,,c".split(","))
    print("a,b,c".split(",", 1))
    print("".split(), "".split(","))
    long_text: str = "word " * 80
    parts: list[str] = long_text.split()
    print(len(parts), parts[0], parts[-1])
    comma: str = ",".join(parts)
    print(split_read_only(comma), len(comma.split(",")))
    print(split_written("p,q,r"), split_written("only"))
    print(string.capwords(" aBc  dEf "))
    print(string.capwords("hello world"))
    print(string.capwords("  "))


main()
