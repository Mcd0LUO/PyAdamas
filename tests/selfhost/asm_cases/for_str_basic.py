def count(s: str) -> int:
    n: int = 0
    for c in s:
        if c == "a":
            n += 1
    return n

def main() -> int:
    print(count("banana"))
    return 0

main()
