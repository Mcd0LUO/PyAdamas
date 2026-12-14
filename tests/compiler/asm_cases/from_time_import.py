# R45 网关：from time import 函数
from time import monotonic, perf_counter

def main() -> int:
    a: float = monotonic()
    b: float = perf_counter()
    print(a > 0.0)
    print(b >= a)
    return 0

main()
