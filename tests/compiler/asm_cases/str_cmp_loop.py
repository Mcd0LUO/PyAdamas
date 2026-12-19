def main() -> int:
    words: list[str] = ["a", "b", "c"]
    i: int = 0
    n: int = 0
    while i < len(words):
        if words[i] == "b":
            n += 1
        i += 1
    print(n)
    return 0

main()
