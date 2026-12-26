# io case: read source -> char-by-char scan (tokenizer sketch: IDENT/NUM/OP/WS)
import sys

def is_ident_start(c: str) -> bool:
    return c.isalpha() or c == "_"

def is_ident(c: str) -> bool:
    return c.isalnum() or c == "_"

def classify(src: str) -> int:
    i: int = 0
    n: int = len(src)
    idents: int = 0
    nums: int = 0
    ops: int = 0
    while i < n:
        c: str = src[i]
        if c.isspace():
            i += 1
            continue
        if is_ident_start(c):
            j: int = i + 1
            while j < n and is_ident(src[j]):
                j += 1
            print("IDENT", src[i:j])
            idents += 1
            i = j
            continue
        if c.isdigit():
            j2: int = i + 1
            while j2 < n and src[j2].isdigit():
                j2 += 1
            print("NUM", src[i:j2])
            nums += 1
            i = j2
            continue
        print("OP", c)
        ops += 1
        i += 1
    print(idents, nums, ops)
    return idents * 100 + nums * 10 + ops

def main() -> int:
    path: str = sys.argv[1]
    w = open(path, "w")
    w.write("x1 = 42 + y2" + chr(10))
    w.write("foo_bar(7)" + chr(10))
    w.close()
    f = open(path, "r")
    src: str = f.read()
    f.close()
    score: int = classify(src)
    print(score)
    parts: list[str] = src.split(chr(10))
    print(len(parts), parts[0].startswith("x1"))
    return 0

sys.exit(main())
