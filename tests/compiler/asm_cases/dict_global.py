TABLE: dict[str, int] = {}

def fill() -> None:
    TABLE["a"] = 1
    TABLE["b"] = 2

def main() -> int:
    fill()
    print(TABLE["a"])
    print(len(TABLE))
    return 0

main()
