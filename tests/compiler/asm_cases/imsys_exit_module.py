import sys

def main() -> int:
    sys.stdout.write("bye\n")
    sys.exit(3)
    return 0

sys.exit(main())
