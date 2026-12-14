# R33 io 用例：写文件 + 重新读回验证（写路径与 CPython 逐字节一致）
import sys

def main() -> int:
    srcpath: str = sys.argv[1]
    dstpath: str = sys.argv[2]
    w = open(srcpath, "w")
    w.write("hello, world" + chr(10))
    w.write("second line" + chr(10))
    w.close()
    r = open(srcpath, "r")
    data: str = r.read()
    r.close()
    out = open(dstpath, "w")
    out.write(data)
    out.write("tail" + chr(10))
    out.close()
    chk = open(dstpath, "r")
    back: str = chk.read()
    chk.close()
    print(len(data), len(back))
    print(back == data + "tail" + chr(10))
    print(back[0:12])
    print(back[len(back) - 5:])
    return 0

sys.exit(main())
