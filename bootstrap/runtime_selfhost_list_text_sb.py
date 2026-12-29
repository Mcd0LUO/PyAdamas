def main() -> None:
    parts: list[str] = []
    i = 0
    while i < 5:
        parts.append("a")
        parts.append("é")
        i += 1
    s = "".join(parts)
    print(len(s), s)


main()
