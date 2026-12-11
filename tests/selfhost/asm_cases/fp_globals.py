g: float = 1.5
print(g)
g = 2
print(g + 0.0)
g += 0.25
print(g)
def bump() -> float:
    return g + 1.0
print(bump())
h = 0.5
print(h + g)
