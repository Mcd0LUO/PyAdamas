# R45 网关：import os 标量成员
import os

def main() -> int:
    print(os.sep)
    print(os.getpid() > 0)
    print(len(os.getcwd()) > 0)
    return 0

main()
