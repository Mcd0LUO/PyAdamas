# import time scalar members
import time

def main() -> int:
    t: float = time.perf_counter()
    print(t > 0.0)
    time.sleep(0.001)
    print(time.monotonic() > 0.0)
    return 0

main()
