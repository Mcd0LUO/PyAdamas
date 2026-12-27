# 0.537: conservative `del` semantics regression.
xs: list[int] = [1, 2, 3]
del xs[1]
print(xs)

d: dict[str, int] = {'a': 1, 'b': 2}
del d['a']
print(d)

y: int = 5
del y
print('after del ok')

# Reassignment revives the name
z: int = 7
del z
z = 9
print(z)

# del inside a branch: no error (the conservative version does not track it)
w: int = 1
if w > 0:
    del w
print('branch del ok')

# --- expect ---
# [1, 3]
# {'b': 2}
# after del ok
# 9
# branch del ok
