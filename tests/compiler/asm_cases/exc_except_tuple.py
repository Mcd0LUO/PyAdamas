def main() -> int:
    try:
        raise KeyError("k")
    except (KeyError, ValueError):
        print(5)
    return 0

main()
