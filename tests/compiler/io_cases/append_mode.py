# io case: append mode (open 'a')
import sys

def main() -> int:
    path: str = sys.argv[1]
    w = open(path, "w")
    w.write("first" + chr(10))
    w.close()
    a = open(path, "a")
    a.write("second" + chr(10))
    a.close()
    r = open(path, "r")
    data: str = r.read()
    r.close()
    parts: list[str] = data.split(chr(10))
    print(len(parts))
    print(parts[0], parts[1])
    print(len(data))
    return 0

sys.exit(main())
