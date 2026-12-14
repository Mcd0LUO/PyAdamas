# R38 G8 canonical：open(path) 缺省 mode（运行期哨兵 0）+ mode 变量传参
import sys

def slurp(path: str, mode: str) -> str:
    f = open(path, mode)
    data: str = f.read()
    f.close()
    return data

def main() -> int:
    p: str = "/tmp/g8_io_default_mode.txt"
    w = open(p, "w")
    w.write("one" + chr(10))
    w.write("two" + chr(10))
    w.close()
    a: str = slurp(p, "r")
    b: str = slurp(p, "rt".replace("t", ""))
    d = open(p)
    c: str = d.read()
    d.close()
    print(len(a))
    print(a == b)
    print(c == a)
    print(b)
    return 0

sys.exit(main())