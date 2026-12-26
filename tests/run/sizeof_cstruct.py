# C structs declared in .cpya also support sizeof (layout from header/declaration).
cimport szstruct as c

print(sizeof(c.pair))
print(sizeof(c.triple))

# --- expect ---
# 16
# 24
