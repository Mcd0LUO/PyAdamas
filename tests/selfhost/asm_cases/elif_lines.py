def classify(n: int, s: str) -> int:
    i: int = 0
    if n > 0 and s[0] == "-":
        i = 1
    elif n > 0 and s[0] == "+":
        i = 2
    elif n > 100:
        i = 3
    else:
        i = 4
    return i

def main() -> int:
    print(classify(3, "-"))
    print(classify(3, "+"))
    print(classify(200, "x"))
    print(classify(0, "x"))
    return 0

main()
