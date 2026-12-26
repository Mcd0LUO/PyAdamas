# io case: str method subset + list[str]
import sys

def classify(c: str) -> bool:
    return c.isalpha() or c == "_"

def count_words(ws: list[str]) -> int:
    return len(ws)

def main() -> int:
    s: str = "  Hello, PyAdamas world  "
    print(s.strip())
    print(s.lstrip())
    print(s.rstrip())
    print(s.strip().lower(), s.strip().upper())
    print(s.find("Py"), s.find("zzz"))
    print(s.startswith("  H"), s.endswith("  "))
    print("abc123".isalnum(), "abc".isalpha(), "123".isdigit(), " ".isspace())
    words: list[str] = "one two three".split(" ")
    print(len(words), words[0], words[1], words[2])
    print(count_words(words))
    xs: list[str] = []
    i: int = 0
    while i < len(words):
        if classify(words[i][0]):
            xs.append(words[i].upper())
        i += 1
    print(len(xs))
    print("|".join(xs))
    commas: list[str] = "a,b,,c".split(",")
    print(len(commas), commas[0], commas[2], commas[3])
    print("mississippi".count("ss"))
    print("a-b-c".replace("-", "+"))
    print(chr(10).join(xs))
    return 0

sys.exit(main())
