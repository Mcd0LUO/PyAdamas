# R38：if/while 分支内改写 str 形参（多出口 release）
import sys

def pick(flag: bool, s: str) -> str:
    if flag:
        s = s + "-yes"
    else:
        s = s + "-no"
    return s

def main() -> int:
    print(pick(True, "a"))
    print(pick(False, "b"))
    return 0

sys.exit(main())