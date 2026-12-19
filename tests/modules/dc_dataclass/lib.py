from dataclasses import dataclass, field


@dataclass
class Item:
    name: str
    qty: int = 1
    tags: list[str] = field(default_factory=list)


def make(n: str) -> Item:
    return Item(n, 5)