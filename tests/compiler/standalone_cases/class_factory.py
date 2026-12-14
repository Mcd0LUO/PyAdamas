# A classmethod must construct the actual receiver, including inherited factories.
class Batch:
    label: str
    counts: tuple[int, int]

    def __init__(self, label: str, count: int = 3) -> None:
        self.label = label
        self.counts = (count, count + 1)

    @classmethod
    def create(owner, name: str, *, copies: int = 2) -> "Batch":
        item = owner(name, count=copies)
        return item

    def name(self) -> str:
        return "base"


class Ticket(Batch):
    def name(self) -> str:
        return "ticket"


a = Batch.create("red")
b = Ticket.create("blue", copies=7)
print(a.name(), a.label, a.counts)
print(b.name(), b.label, b.counts)

# --- expect ---
# base red (2, 3)
# ticket blue (7, 8)
