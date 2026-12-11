def main() -> int:
    a: int = 7
    b: int = 123
    s: str = f"{a:4d}:{b:<6d}!"
    print(s)
    t: str = f"[{a:03d}]"
    print(t)
    f: float = 2.5
    u: str = f"{f:.2f}"
    print(u)
    return 0

main()
