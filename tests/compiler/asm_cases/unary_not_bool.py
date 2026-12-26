# unary not (un.not cmp/setne/xorb sequence) and bool return
def f(a: int, b: int) -> int:
    n: int = 0
    if not a:
        n += 1
    if not a == b:
        n += 10
    return n

def g(x: int) -> bool:
    return not x

def main() -> int:
    print(f(0, 0))
    print(f(1, 1))
    print(f(2, 1))
    n: int = 0
    if g(0):
        n += 1
    if g(5):
        n += 10
    print(n)
    return 0

main()
