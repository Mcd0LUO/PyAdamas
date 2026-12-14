# R45 网关：import time 标量成员
import time

def main() -> int:
    t: float = time.perf_counter()
    print(t > 0.0)
    time.sleep(0.001)
    print(time.monotonic() > 0.0)
    return 0

main()
