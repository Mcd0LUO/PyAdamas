# file slot rebinding (RC dec old value) + two handles open at once
import sys

def main() -> int:
    p1: str = "/tmp/g8_io_reassign1.txt"
    p2: str = "/tmp/g8_io_reassign2.txt"
    w = open(p1, "w")
    w.write("one")
    w.close()
    f = open(p1, "r")
    f = open(p2, "w")
    f.write("two")
    f.close()
    g = open(p1, "r")
    h = open(p2, "r")
    a: str = g.read()
    b: str = h.read()
    g.close()
    h.close()
    print(a)
    print(b)
    return 0

sys.exit(main())