import writerlib
a: list[float] = [1.5]
writerlib.Writer().change(a)
print(a)

# --- expect ---
# [2.5, 3.0]
