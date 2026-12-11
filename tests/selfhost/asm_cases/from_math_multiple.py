# R45 网关：from math import 多个常量（import 语句处初始化全局）
from math import pi, e, tau

def main() -> int:
    print(pi > e)
    print(tau > pi)
    print(pi - e > 0.4)
    return 0

main()
