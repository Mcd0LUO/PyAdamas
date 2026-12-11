def main() -> int:
    try:
        raise ValueError()
    except ValueError:
        print(16)
    return 0

main()
