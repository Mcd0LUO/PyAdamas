# for-range (1-2 args) + % // in loop body
def run(n: int, m: int) -> int:
    s: int = 0
    for i in range(n * 2):
        s += i % 3
    for j in range(1, m + 3):
        s += j // 2
    return s

def main() -> int:
    print(run(5, 5))
    print(run(0, 0))
    return 0

main()
