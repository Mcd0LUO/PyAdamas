# bool-returning functions + and/or/not condition combinations
def is_even(x: int) -> bool:
    return x % 2 == 0

def both_positive(a: int, b: int) -> bool:
    return a > 0 and b > 0

def main() -> int:
    n: int = 0
    if is_even(4):
        n += 1
    if both_positive(1, 2):
        n += 10
    if not both_positive(1, -2):
        n += 100
    print(n)
    return 0

main()
