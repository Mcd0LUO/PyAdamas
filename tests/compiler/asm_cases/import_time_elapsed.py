import sys
import time
def measure() -> float:
    a: float = time.perf_counter()
    b: float = time.perf_counter()
    return b - a
def main() -> int:
    dt: float = measure()
    print(dt >= 0.0)
    print(dt < 3600.0)
    return 0
sys.exit(main())
