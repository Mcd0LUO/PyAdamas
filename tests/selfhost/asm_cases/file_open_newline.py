# R38 G8 canonical：newline= 字面量映射 0..4（None/''/'\n'）
import sys

def main() -> int:
    p: str = "/tmp/g8_io_newline.txt"
    w = open(p, "w", newline="\n")
    w.write("a" + chr(10))
    w.write("b" + chr(10))
    w.close()
    f = open(p, "r", newline="")
    d1: str = f.read()
    f.close()
    g = open(p, "r", newline=None)
    d2: str = g.read()
    g.close()
    print(len(d1))
    print(d1 == d2)
    print(d1)
    return 0

sys.exit(main())