# 449: dict iteration with key changes but unchanged size (del + add) must also error.
# CPython 3.14 raises RuntimeError("dictionary keys changed during iteration") for this,
# while a guard comparing only len missed it. The dict gained a version field: inserting a new key, deleting a key, and
# clear all +1; the guard first compares size (size error), then version when size is unchanged (keys error).


d: dict[str, int] = {"a": 1, "b": 2}
e: dict[str, int] = {"x": 3, "y": 4}
try:
    for pair in zip(d, e):
        k = pair[0]
        del d[k]
        d["n" + k] = 1
except RuntimeError as err:
    print("RE", err)

f: dict[str, int] = {"a": 1, "b": 2}
g: dict[str, int] = {"x": 3, "y": 4}
try:
    for pair in zip(f, g):
        del f[pair[0]]
except RuntimeError as err2:
    print("RE2", err2)

h: dict[str, int] = {"a": 1}
i: dict[str, int] = {"x": 1}
out: str = ""
for pair in zip(h, i):
    out = out + pair[0]
print(out)
# --- expect ---
# RE dictionary keys changed during iteration
# RE2 dictionary changed size during iteration
# a
