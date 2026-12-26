# str parameter rewritten in if/while branches (multi-exit release)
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