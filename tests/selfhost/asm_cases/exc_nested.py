def main() -> int:
    try:
        try:
            raise ValueError("inner")
        except KeyError:
            print(8)
    except ValueError:
        print(9)
    return 0

main()
