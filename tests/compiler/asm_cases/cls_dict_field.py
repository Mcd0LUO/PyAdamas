class C:
    kw: dict[str, str]
    def __init__(self) -> None:
        self.kw = {}
    def get(self, k: str) -> str:
        return self.kw[k]

def main() -> int:
    c: C = C()
    c.kw["a"] = "b"
    print(c.get("a"))
    return 0

main()
