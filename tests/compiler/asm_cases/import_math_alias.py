# R45 网关：import math as m 的编译期模块别名
import math as m

def main() -> int:
    print(m.floor(m.pi))
    print(m.isnan(1.0))
    return 0

main()
