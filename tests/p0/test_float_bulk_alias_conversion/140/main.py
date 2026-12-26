
xs: list[float] = [1.5]
view: list[object] = xs
bad: list[object] = [2.5, "bad"]
try:
    view.extend(bad)
except TypeError:
    print(xs, view, bad)
good: list[object] = [3, 4.5]
view.extend(good)
print(xs, view)
view.extend(view)
print(xs)
out: list[object] = ["start", 0]
out.extend(view)
print(out[0], out[2], out[3], out[4])
out[1:2] = view
print(out[1], out[2], out[3])

# --- expect ---
# [1.5] [1.5] [2.5, 'bad']
# [1.5, 3.0, 4.5] [1.5, 3.0, 4.5]
# [1.5, 3.0, 4.5, 1.5, 3.0, 4.5]
# start 1.5 3.0 4.5
# 1.5 3.0 4.5
