
def make() -> dict[str, object]:
    return {"x": 1.5}

def read(d: dict[str, object]) -> None:
    print(d["x"])

class Reader:
    def __init__(self, v: dict[str, object]) -> None:
        self.v = v
    def emit(self, x: dict[str, object]) -> None:
        print(self.v["x"], x["x"])

table = make()
print(table["x"])
read({"x": 1.5})
read(d={"x": -1.25})
reader = Reader({"x": 3.5})
reader.emit({"x": 4.25})
s: dict[str, float] = {"x": 1.5, "y": -2.5}
d: dict[str, object] = {**s, "y": 2.5}
print(d["x"], d["y"], s["y"])
d.update(s)
print(d["x"], d["y"])
d |= {"x": 22.5}
print(d["x"], s["x"])

# --- expect ---
# 1.5
# 1.5
# -1.25
# 3.5 4.25
# 1.5 2.5 -2.5
# 1.5 -2.5
# 22.5 1.5
