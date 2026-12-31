# Generator-expression walrus targets bind the containing function/module scope.
def collect():
    y: int = 9
    g = (y := v * 2 for v in [1, 2, 3])
    y = 9
    vals = list(g)
    print(vals, y)

collect()
g2 = (z := n + 1 for n in range(4))
z = 99
print(list(g2), z)

# --- expect ---
# [2, 4, 6] 6
# [1, 2, 3, 4] 4
