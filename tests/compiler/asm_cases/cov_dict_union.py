# R56 covmod canonical：dict 的 | 运算（DictCopy + DictUpdate）。
a: dict[str, int] = {"x": 1, "y": 2}
b: dict[str, int] = {"y": 9, "z": 3}
c: dict[str, int] = a | b
print(a)
print(c)
print(len(c), c["y"])

# --- expect ---
# {'x': 1, 'y': 2}
# {'x': 1, 'y': 9, 'z': 3}
# 3 9
