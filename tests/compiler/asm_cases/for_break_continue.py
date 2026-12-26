# break/continue in for loops (jump to for.end / for.incr)
def f(n: int) -> int:
    s: int = 0
    for i in range(n):
        if i == 2:
            continue
        if i == 6:
            break
        s += i
    return s

def main() -> int:
    print(f(0))
    print(f(3))
    print(f(10))
    return 0

main()
