# open error-independent path / default argument combinations (mode default + buffering default)
import sys

def main() -> int:
    p: str = "/tmp/g8_io_args.txt"
    w = open(p, mode="w")
    w.write("x" + chr(10))
    w.close()
    f = open(file=p)
    s: str = f.read()
    f.close()
    g = open(p, "r", -1)
    t: str = g.read()
    g.close()
    print(s == t)
    print(len(s))
    return 0

sys.exit(main())