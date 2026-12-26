# io case: ord/chr/UTF-8 codepoint indexing and slicing
import sys

def main() -> int:
    s: str = "a" + chr(233) + chr(20320)
    print(len(s))
    print(ord(s[0]), ord(s[1]), ord(s[2]))
    print(chr(65), chr(233), chr(20320))
    print(ord(chr(66)))
    c: str = chr(10)
    print(ord(c))
    print(s[0:1], s[1:2], s[2:3], s[::-1])
    print(s[0] + s[2])
    i: int = 0
    while i < len(s):
        print(i, ord(s[i]))
        i += 1
    return 0

sys.exit(main())
