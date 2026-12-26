# io case: open missing file -> uncaught exception (same stdout prefix, rc=1)
import sys

def main() -> int:
    print("before")
    f = open("io_case_no_such_file.txt", "r")
    data: str = f.read()
    f.close()
    print(len(data))
    return 0

sys.exit(main())
