# sys.stdin stream object (file type; not read to avoid depending on stdin)
import sys

def main() -> int:
    f = sys.stdin
    buf: str = ""
    print(len(sys.argv))
    print(buf == "")
    return 0

sys.exit(main())