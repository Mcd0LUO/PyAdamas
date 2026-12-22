import sys


def hot(flag: bool) -> int:
    x: int = 7
    if flag:
        return (x * 3 + ((((((x * 5 * (x * 7)) * (x * 11)) * (x * 13)) * (x * 17)) * (x * 19)) * (x * 23)) + x * 29 + x * 31 + x * 37 + x * 41 + x * 43 + x * 47 + x * 53 + x * 59 + x * 61 + x * 67) % 1000003
    return (x * 5 + ((((((x * 7 * (x * 11)) * (x * 13)) * (x * 17)) * (x * 19)) * (x * 23)) * (x * 29)) + x * 31 + x * 37 + x * 41 + x * 43 + x * 47 + x * 53 + x * 59 + x * 61 + x * 67 + x * 71) % 1000003


def main() -> None:
    args: list[str] = sys.argv
    flag: bool = False
    if len(args) > 1:
        flag = args[1] == "1"
    total: int = 0
    i: int = 0
    while i < 700000:
        total = (total + hot(flag)) % 1000003
        i = i + 1
    print(total)


main()
