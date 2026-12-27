# ifexp branches list[T] and empty list hole list[unknown] unify into list[T].
def f(dims=None) -> list[int]:
    sh = [int(x) for x in dims] if dims is not None else []
    return sh


print(f([1, 2]))
print(f())

# --- expect ---
# [1, 2]
# []
