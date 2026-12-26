def change(xs: list[object]) -> None:
    xs.append(3.0)
    xs[0] = 2.5
a: list[float] = [1.5]
callbacks = [change]
callbacks[0](a)
print(a)

# --- expect ---
# [2.5, 3.0]
