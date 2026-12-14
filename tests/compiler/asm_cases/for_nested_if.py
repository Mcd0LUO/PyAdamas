# R31 asm3：for + 嵌套 if/else
def classify(n: int) -> int:
    s: int = 0
    for i in range(n):
        if i % 2 == 0:
            if i % 3 == 0:
                s += i
            else:
                s += 1
        else:
            s -= 1
    return s

def main() -> int:
    print(classify(10))
    print(classify(1))
    return 0

main()
