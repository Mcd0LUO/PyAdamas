# R38 G8 canonical：write / flush / close / 'a' 追加模式
import sys

def main() -> int:
    p: str = "/tmp/g8_io_flush_append.txt"
    w = open(p, "w")
    w.write("first" + chr(10))
    w.flush()
    w.write("second" + chr(10))
    w.close()
    a = open(p, "a")
    a.write("third" + chr(10))
    a.close()
    r = open(p, "r")
    data: str = r.read()
    r.close()
    print(len(data))
    print(data)
    return 0

sys.exit(main())