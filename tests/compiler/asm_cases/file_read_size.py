# read(n) partial read + read to EOF (-1 default)
import sys

def main() -> int:
    p: str = "/tmp/g8_io_read_size.txt"
    w = open(p, "w")
    w.write("abcdef" + chr(10) + "ghij")
    w.close()
    f = open(p, "r")
    a: str = f.read(3)
    b: str = f.read(4)
    c: str = f.read()
    d: str = f.read()
    f.close()
    print(a)
    print(b)
    print(c)
    print(len(d))
    return 0

sys.exit(main())