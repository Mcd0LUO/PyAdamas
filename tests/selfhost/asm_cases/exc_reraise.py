def main() -> int:
    try:
        try:
            raise ValueError("x")
        except ValueError:
            raise
    except ValueError:
        print(13)
    return 0

main()
