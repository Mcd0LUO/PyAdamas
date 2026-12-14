# R33 io 用例：sys.argv 字符串列表（长度/下标/切片/遍历）
import sys

def main() -> int:
    args: list[str] = sys.argv
    print(len(args))
    print(args[1])
    print(args[2])
    tail: list[str] = args[1:]
    print(len(tail), tail[0], tail[1])
    i: int = 1
    while i < len(args):
        a: str = args[i]
        print(i, a, len(a))
        i += 1
    for a in tail:
        print("arg", a)
    return 0

sys.exit(main())
