def main() -> int:
    s: str = "abcdef"
    n: int = 0
    for c in s:
        if c == "c":
            break
        if c == "a":
            continue
        n += 1
    print(n)
    return 0

main()
