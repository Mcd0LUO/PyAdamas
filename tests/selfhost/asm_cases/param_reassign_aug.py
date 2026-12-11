# R38：str 形参 +=（pa_str_concat 路径）；写过的形参槽 owned
import sys

def addtail(s: str, tail: str) -> str:
    s += tail
    return s

def main() -> int:
    print(addtail("ab", "cd"))
    return 0

sys.exit(main())