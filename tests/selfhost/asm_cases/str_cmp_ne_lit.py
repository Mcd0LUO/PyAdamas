def check(s: str) -> int:
    if s == "on":
        return 1
    if s != "off":
        return 2
    return 0

def main() -> int:
    print(check("on"))
    print(check("off"))
    print(check("other"))
    return 0

main()
