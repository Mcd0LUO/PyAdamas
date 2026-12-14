def main() -> int:
    try:
        raise ValueError("bad")
    except KeyError:
        print(6)
    except ValueError:
        print(7)
    return 0

main()
