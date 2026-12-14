def sum_to(n: int) -> big:
    acc: big = 0
    i: int = 1
    while i <= n:
        acc = acc + i
        i = i + 1
    return acc

def main() -> int:
    x: big = 18446744073709551619
    if x:
        print(x)
    if not x:
        print(1)
    while x > 18446744073709551610:
        x = x - 1
    print(x)
    print(sum_to(10))
    return 0

main()
