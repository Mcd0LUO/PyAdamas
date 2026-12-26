# from math import functions (global decl = func(...), call sites hit native symbols)
from math import sqrt, floor

def main() -> int:
    x: float = sqrt(2.0)
    print(x > 1.4)
    print(floor(x))
    return 0

main()
