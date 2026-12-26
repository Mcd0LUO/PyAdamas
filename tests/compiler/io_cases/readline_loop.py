# io case: readline loop + rstrip/split/join
import sys

def main() -> int:
    path: str = sys.argv[1]
    w = open(path, "w")
    w.write("alpha beta" + chr(10))
    w.write("gamma" + chr(10))
    w.write("delta epsilon zeta" + chr(10))
    w.close()
    f = open(path, "r")
    lines: list[str] = []
    line: str = f.readline()
    while len(line) > 0:
        lines.append(line.rstrip(chr(10)))
        line = f.readline()
    f.close()
    print(len(lines))
    i: int = 0
    while i < len(lines):
        parts: list[str] = lines[i].split(" ")
        print(lines[i], len(parts))
        i += 1
    joined: str = ",".join(lines)
    print(joined)
    print(joined[::-1])
    print(joined.count("a"), joined.replace("a", "A"))
    return 0

sys.exit(main())
