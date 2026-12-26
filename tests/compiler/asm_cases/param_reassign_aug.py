# str parameter += (pa_str_concat path); written parameter slot becomes owned
import sys

def addtail(s: str, tail: str) -> str:
    s += tail
    return s

def main() -> int:
    print(addtail("ab", "cd"))
    return 0

sys.exit(main())