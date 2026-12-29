from pathlib import Path


def main() -> None:
    a = Path("/a") / "b/c"
    b = Path("/a//b/./c")
    c = Path("/a/b/d")
    print(int(a == b), int(a != b), int(a == c), int(a != c))
    print(int(a < c), int(a <= b), int(c > a), int(b >= a))


main()

# --- expect ---
# 1 0 0 1
# 1 1 1 1
