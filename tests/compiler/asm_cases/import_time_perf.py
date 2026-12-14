import sys
import time
def main() -> int:
    t0: float = time.perf_counter()
    t1: float = time.perf_counter()
    print(t1 >= t0)
    print(t0 > 0.0)
    return 0
sys.exit(main())
