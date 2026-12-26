# nested if/else + // % branch bodies
def f(a: int, b: int) -> int:
    r: int = 0
    if a > b:
        if a % 2 == 0:
            r = a // 2
        else:
            r = a * 2
    else:
        if b % 3 == 0:
            r = b // 3
        else:
            r = b + 1
    return r

def main() -> int:
    print(f(10, 3))
    print(f(7, 3))
    print(f(2, 9))
    print(f(2, 8))
    return 0

main()
