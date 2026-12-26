# variable divisor // and % (generic idivq + floor/mod correction sequence)
def dm(a: int, b: int) -> int:
    return a // b * 100 + a % b

def main() -> int:
    print(dm(17, 5))
    print(dm(-17, 5))
    print(dm(17, -5))
    print(dm(-17, -5))
    print(dm(0, 7))
    return 0

main()
