def classify(a: str, b: str) -> int:
    r: int = 0
    if a == b:
        r += 1
    if a != b:
        r += 2
    if a < b:
        r += 4
    if a <= b:
        r += 8
    if a > b:
        r += 16
    if a >= b:
        r += 32
    return r

def main() -> int:
    print(classify("abc", "abd"))
    print(classify("abc", "abc"))
    print(classify("b", "a"))
    print(classify("", "a"))
    return 0

main()
