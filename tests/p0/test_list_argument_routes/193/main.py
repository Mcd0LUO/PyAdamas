class Writer:
    def change(self, xs: list[object]) -> None:
        xs.append(3.0)
        xs[0] = 2.5
a: list[float] = [1.5]
Writer().change(xs=a)
print(a)

# --- expect ---
# [2.5, 3.0]
