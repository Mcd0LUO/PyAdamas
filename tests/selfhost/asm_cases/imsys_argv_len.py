import sys

def argc() -> int:
    args: list[str] = sys.argv
    return len(args)

def main() -> int:
    n: int = argc()
    if n >= 1:
        print("argv>=1")
    else:
        print("argv<1")
    return 0

main()
