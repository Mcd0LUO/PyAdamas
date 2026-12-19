from defs import Box
from mid import f_lit, f_var, f_tern

print(f_lit([Box(3)]))
print(f_lit([5]))
print(f_var([Box(4)], 0))
print(f_tern([Box(6)]))

# --- expect ---
# 3
# 0
# 4
# 6
