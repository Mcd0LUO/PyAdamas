# pyadamas: type-tags
def rebind() -> None:
    value: object = None
    value = 1
    value = 2.5
    print(repr(value))
    value = True
    value = -3.75
    print(repr(value))

rebind()
# --- expect ---
# 2.5
# -3.75
