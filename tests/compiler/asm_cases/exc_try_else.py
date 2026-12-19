def main() -> int:
    try:
        print(10)
    except ValueError:
        print(11)
    else:
        print(12)
    return 0

main()
