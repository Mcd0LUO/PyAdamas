def main() -> int:
    try:
        try:
            raise ValueError("y")
        except ValueError as e:
            raise e
    except ValueError:
        print(14)
    return 0

main()
