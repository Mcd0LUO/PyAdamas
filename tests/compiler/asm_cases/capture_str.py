def main() -> int:
    s = "hi"
    def f() -> str:
        return s + "!"
    return len(f())
print(main())
