class Record:
    name: str
    count: int

    def __init__(self) -> None:
        self.name = "initial"
        self.count = 4


r = Record()
print(hasattr(r, "name"), hasattr(r, "missing"))
setattr(r, "name", "piece-" + str(r.count))
setattr(r, "count", 9)
print(getattr(r, "name"), getattr(r, "count"), getattr(r, "missing", 77))

# --- expect ---
# True False
# piece-4 9 77
