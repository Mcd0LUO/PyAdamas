def main() -> int:
    try:
        raise ValueError("bad")
    except ValueError:
        print(3)
    finally:
        print(4)
    return 0

main()
