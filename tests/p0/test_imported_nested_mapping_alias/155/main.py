import reader
d: dict[str, list[int]] = {"x": [3]}
print(reader.read(d))

# --- expect ---
# 3
