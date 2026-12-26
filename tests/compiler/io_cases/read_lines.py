# io case: open/read/close + line/char count
import sys

def main() -> int:
    path: str = sys.argv[1]
    w = open(path, "w")
    w.write("alpha beta" + chr(10))
    w.write("gamma" + chr(10))
    w.write(chr(10))
    w.write("delta epsilon zeta" + chr(10))
    w.close()
    f = open(path, "r")
    data: str = f.read()
    f.close()
    print(len(data))
    n: int = 0
    i: int = 0
    while i < len(data):
        if data[i] == chr(10):
            n += 1
        i += 1
    print(n)
    print(data[0], data[len(data) - 1])
    print(data[0:5])
    print(data.find("epsilon"))
    print(data.startswith("alpha"), data.endswith(chr(10)))
    return 0

sys.exit(main())
