def checksum(s: str) -> int:
    i: int = 0
    total: int = 0
    while i < len(s):
        total += ord(s[i])
        i += 1
    return total

def main() -> int:
    print(checksum("abc"))
    print(checksum(""))
    print(checksum("xyz"))
    return 0

main()
