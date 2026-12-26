# BUG-2: read after del. The earlier conservative del was only visible within the same statements
# sequence, so reading x in try/if/for body after `del x` went undetected, and lowering zeroed the slot
# then silently printed 0 (CPython raises NameError). Fixed: nested blocks inherit the outer deleted set.
# This case covers the "must not false-positive" half: reassign in block (revival), del does not escape block,
# function body is a new scope. See tests/strict/del_after_del_nested.py for definite-deletion rejection.
a: int = 1
del a
if True:
    a = 2
print(a)

b: int = 1
del b
def use_global() -> int:
    return b
b = 3
print(use_global())

c: int = 1
del c
for i in range(3):
    c = i
print(c)

d: int = 1
del d
while True:
    d = 5
    break
print(d)

e: int = 1
del e
try:
    e = 9
except Exception:
    pass
print(e)

f: int = 1
if f > 0:
    del f
print('branch del ok')

g: int = 7
del g
g = 8
print(g)

# --- expect ---
# 2
# 3
# 2
# 5
# 9
# branch del ok
# 8
