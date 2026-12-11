def main() -> int:
    s: str = "ab"
    try:
        s = s + "cd"
        print(s)
    except ValueError:
        print(17)
    finally:
        print(18)
    return 0

main()
