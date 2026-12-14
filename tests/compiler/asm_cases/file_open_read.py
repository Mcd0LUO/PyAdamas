# R38 G8 canonical：open(path, mode, encoding=, newline=) / read / close + 返回 str
import sys

def read_source(path: str) -> str:
    f = open(path, "r", encoding="utf-8", newline="")
    src: str = f.read()
    f.close()
    return src

def main() -> int:
    w = open("/tmp/g8_io_open_read.txt", "w")
    w.write("alpha" + chr(10))
    w.write("beta" + chr(10))
    w.close()
    src: str = read_source("/tmp/g8_io_open_read.txt")
    print(len(src))
    print(src)
    return 0

sys.exit(main())