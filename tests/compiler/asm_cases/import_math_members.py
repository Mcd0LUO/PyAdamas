# R45 网关：import math 成员调用/常量（canonical IR/asm 逐字节）
import math

def main() -> int:
    print(math.floor(2.7))
    print(math.ceil(2.1))
    print(math.pow(2.0, 3.0))
    print(math.pi)
    return 0

main()
