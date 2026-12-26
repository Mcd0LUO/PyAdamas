# readline loop + line slot rebinding (heap slot overwrite decs old value)
import sys

def main() -> int:
    p: str = "/tmp/g8_io_readline.txt"
    w = open(p, "w")
    w.write("aa" + chr(10))
    w.write("bb" + chr(10))
    w.write("cc")
    w.close()
    f = open(p, "r")
    n: int = 0
    line: str = f.readline()
    while len(line) > 0:
        n += 1
        print(line)
        line = f.readline()
    f.close()
    print(n)
    return 0

sys.exit(main())