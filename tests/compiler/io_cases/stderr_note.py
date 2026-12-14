# R33 io 用例：sys.stderr.write / sys.stdout 文件对象
import sys

def main() -> int:
    out = sys.stdout
    err = sys.stderr
    out.write("out1" + chr(10))
    err.write("err hidden" + chr(10))
    print("out2")
    sys.stderr.write("err2" + chr(10))
    print(str(123), str(4.5))
    return 0

sys.exit(main())
