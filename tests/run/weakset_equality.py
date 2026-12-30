# WeakSet membership/discard follow referent equality and hash.
import weakref


class Box:
    key: int

    def __init__(self, key: int) -> None:
        self.key = key

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Box):
            return self.key == other.key
        return False

    def __hash__(self) -> int:
        return self.key


b1 = Box(1)
b2 = Box(2)
ws = weakref.WeakSet()
ws.add(b1)
ws.add(b2)
print("weaklen", len(ws))
b3 = Box(1)
print("weakin", b3 in ws)
ws.discard(b3)
print("weakafter", len(ws))

# --- expect ---
# weaklen 2
# weakin True
# weakafter 1
