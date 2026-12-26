# open(...).read() temporary chain (receiver on temp stack)
import sys

def main() -> int:
    p: str = "/tmp/g8_io_chain.txt"
    w = open(p, "w")
    w.write("chain" + chr(10))
    w.close()
    s: str = open(p).read()
    n: int = len(open(p, "r").read())
    print(s)
    print(n)
    return 0

sys.exit(main())