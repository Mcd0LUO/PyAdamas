# R45 网关：import random 标量成员（seed 缺省实参 = INT64_MIN 哨兵）
import random

def main() -> int:
    random.seed(1)
    x: float = random.random()
    print(x >= 0.0)
    print(x < 1.0)
    print(random.randint(0, 5) >= 0)
    return 0

main()
