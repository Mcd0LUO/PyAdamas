def main(s: str) -> int:
    def f() -> int:
        return len(s)
    return f()
print(main("abcd"))
