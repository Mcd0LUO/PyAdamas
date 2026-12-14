def cut(s: str, a: int, b: int) -> str:
    return s[a:b]

def main() -> int:
    s: str = "0123456789"
    i: int = 2
    j: int = 7
    print(cut(s, i, j))
    print(s[i:j + 2])
    print(s[len(s) - 3:])
    print(s[:len(s) // 2])
    return 0

main()
