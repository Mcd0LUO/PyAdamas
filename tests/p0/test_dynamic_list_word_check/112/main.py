
def first(a: list[object]) -> int:
    xs: list[int] = a
    return xs[0]
ok: list[object] = [3]
bad: list[object] = [2.5]
print(first(ok))
try:
    print(first(bad))
except TypeError:
    print("rejected")

# --- expect ---
# 3
# rejected
