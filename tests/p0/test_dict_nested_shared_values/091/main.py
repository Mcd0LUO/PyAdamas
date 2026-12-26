
src: dict[str, list[float]] = {"k": [1.25]}
dst: dict[str, list[object]] = {}
dst.update(src)
dst["k"].append(2.5)
print(src["k"] is dst["k"], src["k"][1], dst["k"][0])
print(src is dst)

# --- expect ---
# True 2.5 1.25
# False
