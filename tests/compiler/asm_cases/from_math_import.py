# R45 网关：from math import 函数（全局声明 = func(...)，调用点直达 native 符号）
from math import sqrt, floor

def main() -> int:
    x: float = sqrt(2.0)
    print(x > 1.4)
    print(floor(x))
    return 0

main()
