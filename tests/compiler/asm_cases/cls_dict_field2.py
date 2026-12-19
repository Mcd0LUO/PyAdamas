class Env:
    table: dict[str, int]
    count: int
    def __init__(self) -> None:
        self.table = {}
        self.count = 0
    def put(self, k: str, v: int) -> None:
        self.table[k] = v
        self.count += 1
    def get(self, k: str) -> int:
        return self.table[k]

def main() -> int:
    e: Env = Env()
    e.put("one", 1)
    e.put("two", 2)
    print(e.count)
    print(e.get("two"))
    return 0

main()
