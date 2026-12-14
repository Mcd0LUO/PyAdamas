import sys

def check(n: int) -> int:
    if n < 2:
        sys.stderr.write("too-few\n")
        sys.exit(2)
        return 1
    return 0

def main() -> int:
    r: int = check(len(sys.argv))
    sys.stdout.write("r=" + chr(48 + r) + "\n")
    return 0

sys.exit(main())
