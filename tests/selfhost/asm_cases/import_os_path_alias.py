# R45 网关：import os.path as op（子模块别名 + 成员调用）
import os.path as op

def main() -> int:
    print(op.exists("/tmp"))
    print(op.basename("/tmp/x.txt"))
    print(op.isdir("/tmp"))
    return 0

main()
