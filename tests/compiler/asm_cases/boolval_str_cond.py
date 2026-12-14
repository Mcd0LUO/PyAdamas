def truthy(s: str) -> int:
    if s or "default":
        return 1
    return 0

def main() -> int:
    print(truthy(""))
    print(truthy("x"))
    if "" or "":
        print("both-empty")
    else:
        print("empty")
    return 0

main()
