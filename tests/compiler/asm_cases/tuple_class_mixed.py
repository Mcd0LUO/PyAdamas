class Tok:
    v: int
    def __init__(self, x: int) -> None:
        self.v = x

def pair(x: int) -> tuple[Tok, int]:
    return (Tok(x), x + 1)

def esc(ch: str) -> tuple[str, int]:
    if ch == "n":
        return ("\n", 2)
    return (ch, 1)

def main() -> int:
    r: tuple[Tok, int] = pair(4)
    print(r[0].v, r[1])
    e: tuple[str, int] = esc("n")
    print(len(e[0]), e[1])
    return 0

main()
