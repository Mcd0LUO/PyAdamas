def count_vowel(s: str) -> int:
    i: int = 0
    n: int = 0
    while i < len(s):
        o: int = ord(s[i])
        if o == 97 or o == 101 or o == 105 or o == 111 or o == 117:
            n += 1
        i += 1
    return n

def main() -> int:
    print(count_vowel("aeiou xyz"))
    print(count_vowel(""))
    return 0

main()
