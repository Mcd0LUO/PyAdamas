# R45 网关：from os import 常量（str 常量全局初始化 + RC）
from os import sep, linesep

def main() -> int:
    print(sep)
    print(len(linesep) >= 1)
    print(linesep == chr(10))
    return 0

main()
