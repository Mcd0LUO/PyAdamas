# import os.path as op (submodule alias + member calls)
import os.path as op

def main() -> int:
    print(op.exists("/tmp"))
    print(op.basename("/tmp/x.txt"))
    print(op.isdir("/tmp"))
    return 0

main()
