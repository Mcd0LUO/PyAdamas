# open/read/close inside a loop (per-iteration statement watermark mark/cleanup)
import sys

def main() -> int:
    i: int = 0
    while i < 3:
        p: str = "/tmp/g8_io_loop_" + chr(48 + i) + ".txt"
        w = open(p, "w")
        w.write("v" + chr(48 + i))
        w.close()
        r = open(p, "r")
        s: str = r.read()
        r.close()
        print(s)
        i += 1
    return 0

sys.exit(main())