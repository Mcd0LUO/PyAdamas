
def take(d: dict[int, float]) -> float:
    return d[1]

def widened(d: dict[int, int]) -> dict[int, float]:
    return d

class Base:
    def read(self, d: dict[int, float]) -> float:
        return d[1]

class Reader(Base):
    pass
