import writerlib
a: list[float] = [1.5]
writerlib.change(xs=a)
print(a)

# --- expect ---
# [2.5, 3.0]
