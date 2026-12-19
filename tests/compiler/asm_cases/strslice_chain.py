def head(s: str) -> str:
    return s[:3]

def main() -> int:
    s: str = "hello world"
    a: str = head(s)
    b: str = a + s[3:5]
    print(a)
    print(b)
    print(len(s[6:]))
    print(s[0:1] + s[1:2])
    return 0

main()
