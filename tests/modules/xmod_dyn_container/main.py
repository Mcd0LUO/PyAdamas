from defs import Box
from mid import first_get, only_box

print(first_get([Box(5)]))
print(only_box([Box(7)]))
print(first_get([Box(9), Box(1)]))

# --- expect ---
# 5
# 7
# 9
