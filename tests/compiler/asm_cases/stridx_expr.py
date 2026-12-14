def pick(s: str) -> str:
    return s[1:4]

def main() -> int:
    print(pick("abcdef"))
    t: str = pick("xyz")[0]
    print(t)
    if ord(pick("hello")[0]) == 101:
        print("ok")
    return 0

main()
