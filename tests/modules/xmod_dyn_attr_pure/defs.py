class Base:
    def __init__(self, v: int) -> None:
        self.x = v

def put(o: object, k: str, v: object) -> None:
    setattr(o, k, v)

def fetch(o: object, k: str) -> object:
    return getattr(o, k)
