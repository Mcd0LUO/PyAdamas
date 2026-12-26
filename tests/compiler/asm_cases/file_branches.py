# file opened/read in if/else branches (slot release on fallback)
import sys

def load(flag: bool, p1: str, p2: str) -> str:
    data: str = ""
    if flag:
        f = open(p1, "r")
        data = f.read()
        f.close()
    else:
        g = open(p2, "r")
        data = g.read()
        g.close()
    return data

def main() -> int:
    p1: str = "/tmp/g8_io_branch1.txt"
    p2: str = "/tmp/g8_io_branch2.txt"
    w = open(p1, "w")
    w.write("left" + chr(10))
    w.close()
    w2 = open(p2, "w")
    w2.write("right" + chr(10))
    w2.close()
    a: str = load(True, p1, p2)
    b: str = load(False, p1, p2)
    print(a)
    print(b)
    return 0

sys.exit(main())