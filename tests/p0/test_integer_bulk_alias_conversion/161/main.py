
xs: list[int] = [1]
bad: list[object] = [2, 3.5]
try:
    xs.extend(bad)
except TypeError:
    print("extend rejected", xs)
try:
    xs[:] = bad
except TypeError:
    print("slice rejected", xs)
good: list[object] = [3, 4]
xs.extend(good)
xs[:1] = good
print(xs)

# --- expect ---
# extend rejected [1]
# slice rejected [1]
# [3, 4, 3, 4]
