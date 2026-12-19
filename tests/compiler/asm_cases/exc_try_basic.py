def main() -> int:
    try:
        raise ValueError("bad")
    except ValueError:
        print(1)
    return 0

main()
