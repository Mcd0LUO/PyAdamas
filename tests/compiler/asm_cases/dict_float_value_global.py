# dict[str, float] global + subscript read + float comparison.
d: dict[str, float] = {"x": -0.25}
v: float = d["x"]
print(v < 0.0, v * 2.0 == -0.5)
