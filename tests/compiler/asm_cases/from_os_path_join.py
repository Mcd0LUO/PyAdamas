# R45 网关：from os.path import join（变长 native 函数：list[str] 装配）
from os.path import join

def main() -> int:
    print(join("a", "b"))
    print(join("a", "b", "c"))
    return 0

main()
