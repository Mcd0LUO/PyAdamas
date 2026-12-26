a: dict[str, float] = {"x": 1}
print(a["x"])
b = {"x": 1}
b["y"] = "s"
print(len(b))

# --- expect ---
# 1.0
# 2
