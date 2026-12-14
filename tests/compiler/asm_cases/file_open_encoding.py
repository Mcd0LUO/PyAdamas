# R38 G8 canonical：encoding=/errors= 关键字 → pa_file_config；file=/mode= 关键字
import sys

def main() -> int:
    p: str = "/tmp/g8_io_encoding.txt"
    enc: str = "utf-8"
    w = open(file=p, mode="w", encoding=enc, errors="strict")
    w.write("plain text" + chr(10))
    w.close()
    r = open(p, "r", errors="strict")
    s: str = r.read()
    r.close()
    print(len(s))
    print(s)
    return 0

sys.exit(main())