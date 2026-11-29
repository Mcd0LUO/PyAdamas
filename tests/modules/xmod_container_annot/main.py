from defs import Box
from mid import f_annot, f_param

print(f_annot([Box(3)]))
print(f_param([Box(4)]))

# --- expect ---
# 3
# 4
