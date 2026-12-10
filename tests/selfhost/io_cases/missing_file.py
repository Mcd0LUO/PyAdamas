# R33 io 用例：open 不存在的文件 -> 未捕获异常（stdout 前缀一致，rc=1）
import sys

def main() -> int:
    print("before")
    f = open("io_case_no_such_file.txt", "r")
    data: str = f.read()
    f.close()
    print(len(data))
    return 0

sys.exit(main())
