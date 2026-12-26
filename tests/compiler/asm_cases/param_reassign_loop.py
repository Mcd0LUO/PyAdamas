# str parameter rewritten in a loop (exit release and loop watermark)
import sys

def grow(s: str) -> str:
    i: int = 0
    while i < 3:
        s = s + "x"
        i += 1
    return s

def main() -> int:
    print(grow("z"))
    return 0

sys.exit(main())