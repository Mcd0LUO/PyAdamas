# R45 网关：import sys 常量成员（const.int/const.str 折叠）
import sys

def main() -> int:
    print(sys.maxsize > 0)
    print(sys.platform)
    print(sys.byteorder)
    return 0

main()
