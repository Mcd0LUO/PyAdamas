# nested while + // % (two accumulators)
def run(n: int) -> int:
    s: int = 0
    i: int = 0
    while i < n:
        j: int = i
        while j > 0:
            s += (i * j) % 5
            j = j // 2
        i += 1
    return s

def main() -> int:
    print(run(0))
    print(run(3))
    print(run(9))
    return 0

main()
