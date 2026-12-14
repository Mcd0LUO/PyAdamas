# R38 G8 canonical：sys.stdin 流对象（哪咤为 file；不读，避免依赖 stdin）
import sys

def main() -> int:
    f = sys.stdin
    buf: str = ""
    print(len(sys.argv))
    print(buf == "")
    return 0

sys.exit(main())