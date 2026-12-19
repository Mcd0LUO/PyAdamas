def main() -> int:
    def tag(s: str) -> str:
        return "[" + s + "]"

    print(tag("a"), tag("bb"))
    return len(tag("xy"))


print(main())