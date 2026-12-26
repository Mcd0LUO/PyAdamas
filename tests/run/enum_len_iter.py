# Single-file check of enum class len() and iteration (imported classes use the same check).
# len(Color) was rejected by typecheck before (object of type 'type[Color]'),
# now returns the member count, matching CPython.
from enum import Enum

class Color(Enum):
    RED = 1
    GREEN = 2
    BLUE = 3

print(len(Color))
for m in Color:
    print(m.name, m.value)
print([m.value for m in Color])
print(list(Color)[2].name)
print(Color(len(Color)).name)

# --- expect ---
# 3
# RED 1
# GREEN 2
# BLUE 3
# [1, 2, 3]
# BLUE
# BLUE
