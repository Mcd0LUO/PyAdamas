def g() -> int:
    raise ValueError("deep")

def main() -> int:
    try:
        print(g())
    except ValueError:
        print(15)
    return 0

main()
