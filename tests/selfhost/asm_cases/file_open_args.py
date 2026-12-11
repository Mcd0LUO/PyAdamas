# R38 G8 canonical：open 的错误无关路径 / 缺省参数组合（mode 缺省 + buffering 缺省）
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