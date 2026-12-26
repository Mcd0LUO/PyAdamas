# pyadamas: type-tags
# RC and repr for unknown slots/container elements under type-tag rules.
#
# Historical shape: take((7, 8)) through object lost tags (tuple printed as list, set as
# internal dict, bytes as str). This case pins container type preservation for unknown
# params/returns under type tags. Output byte-identical with CPython 3.14.

def take(x: object) -> object:
    return x


t: object = take((7, 8))
print(repr(t))
u: object = take({9})
print(repr(u))
w: object = take(b"q")
print(repr(w))

# --- expect ---
# (7, 8)
# {9}
# b'q'
