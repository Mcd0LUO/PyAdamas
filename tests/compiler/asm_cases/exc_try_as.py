def main() -> int:
    try:
        raise ValueError("bad")
    except ValueError as e:
        print(2)
    return 0

main()
