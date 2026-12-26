# import random scalar members (seed default = INT64_MIN sentinel)
import random

def main() -> int:
    random.seed(1)
    x: float = random.random()
    print(x >= 0.0)
    print(x < 1.0)
    print(random.randint(0, 5) >= 0)
    return 0

main()
