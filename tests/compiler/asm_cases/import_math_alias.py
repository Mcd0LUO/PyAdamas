# compile-time module alias for import math as m
import math as m

def main() -> int:
    print(m.floor(m.pi))
    print(m.isnan(1.0))
    return 0

main()
