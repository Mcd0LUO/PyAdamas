# R45 网关：一条 import 语句多个模块（IR 零指令，模块别名各自登记）
import math, os

def main() -> int:
    print(os.getpid() > 0)
    print(math.floor(2.9))
    return 0

main()
