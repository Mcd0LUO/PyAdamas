class Tok:
    kind: str
    def __init__(self) -> None:
        self.kind = "NAME"

def main() -> int:
    t: Tok = Tok()
    if t.kind == "NAME":
        print(1)
    return 0

main()
