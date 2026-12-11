def reverse(s: str) -> str:
    out: str = ""
    i: int = len(s) - 1
    while i >= 0:
        out = out + s[i]
        i -= 1
    return out

def main() -> int:
    print(reverse("pyadamas"))
    print(reverse(""))
    print(reverse("xy"))
    return 0

main()
